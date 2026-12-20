# -*- coding: utf-8 -*-
"""
Jarvis / Wiko: asistente de voz personal para Windows.
- Escucha siempre (sin internet) con Vosk y transcribe con precisión usando Whisper local.
- Ejecuta órdenes: abrir e imprimir temas/apuntes de la uni o archivos del Escritorio/Descargas/Documentos,
  apps, webs, Spotify, UBUVirtual, hora, recordatorios...
- Responde con voz (Microsoft Edge TTS; si no hay internet, la voz de Windows).
- Para todo lo demás conversa con una IA local gratuita (Ollama), si está instalada.
"""
import collections
import json
import os
import queue
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
LOG_PATH = BASE / "jarvis.log"


for _flujo in (sys.stdout, sys.stderr):  # con python.exe en consola de Windows, un emoji tiraba el cerebro ("charmap")
    try:
        _flujo.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _instalar_registro_de_errores():
    import faulthandler
    import traceback

    try:
        faulthandler.enable(file=open(BASE / "fallos_graves.log", "a", encoding="utf-8"), all_threads=True)
    except Exception:
        pass
    sys.excepthook = lambda t, v, tb: log("ERROR sin capturar: " + "".join(traceback.format_exception(t, v, tb)))
    threading.excepthook = lambda a: log(f"ERROR en el hilo {a.thread.name if a.thread else '?'}: "
                                         + "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass


def cargar_config():
    with open(CONFIG_PATH, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    try:  # la clave de Gemini vive cifrada en secretos.dat; si aún estaba en config.json, se migra
        import secretos
        from funciones import guardar_config

        if cfg.get("gemini_api_key"):
            secretos.migrar_config(cfg, guardar_config)
        elif secretos.tiene("gemini_api_key"):
            cfg["gemini_api_key"] = secretos.obtener("gemini_api_key")
    except Exception as e:
        log(f"credenciales: {e}")
    return cfg


# ---------------------------------------------------------------- texto


def norm(s):
    s = unicodedata.normalize("NFD", str(s).lower().replace("ñ", "\x00"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").replace("\x00", "ñ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9ñ ]", " ", s)).strip()


NUMEROS = {
    "uno": 1, "un": 1, "primer": 1, "primero": 1, "primera": 1,
    "dos": 2, "segundo": 2, "segunda": 2,
    "tres": 3, "tercer": 3, "tercero": 3, "tercera": 3,
    "cuatro": 4, "cuarto": 4, "cuarta": 4,
    "cinco": 5, "quinto": 5, "quinta": 5,
    "seis": 6, "sexto": 6, "sexta": 6,
    "siete": 7, "septimo": 7, "septima": 7,
    "ocho": 8, "octavo": 8, "octava": 8,
    "nueve": 9, "noveno": 9, "novena": 9,
    "diez": 10, "decimo": 10, "decima": 10,
    "once": 11, "doce": 12,
}


def numero_tema(t):
    """'el primer tema' / 'tema tres' / 'tema 3' -> 3"""
    m = re.search(r"tema (\d+)", t)
    if m:
        return int(m.group(1))
    m = re.search(r"tema (\w+)", t)
    if m and m.group(1) in NUMEROS:
        return NUMEROS[m.group(1)]
    m = re.search(r"(\w+) tema", t)
    if m and m.group(1) in NUMEROS:
        return NUMEROS[m.group(1)]
    return None


# ---------------------------------------------------------------- acciones del sistema


def abrir(objetivo):
    """Abre un archivo, carpeta, URL, protocolo o app por su nombre en Windows."""
    log(f"abrir {objetivo}")
    if sys.platform == "win32":
        objetivo = str(objetivo)
        if os.path.exists(objetivo) or re.match(r"^[a-z]+:", objetivo, re.I):
            os.startfile(objetivo)
        else:
            subprocess.Popen(["cmd", "/c", "start", "", objetivo], creationflags=0x08000000)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(objetivo)])
    else:
        subprocess.Popen(["xdg-open", str(objetivo)])


from funciones import VERBOS_ACCION  # noqa: E402

# confirmaciones de acciones sencillas: en vez de hablar, suena un "ding"
SILENCIABLES = re.compile(
    r"^(Abriendo|Aquí tiene|Le abro|Hecho|Cerrando|Buscando|Poniendo|Le pongo|Para eso estoy|Un placer|Siempre a mano|A su servicio\. Llámeme|"
    r"Anotado|Cancelado|Entendido, lo dejamos|Como prefiera)")


def ding(grave=False):
    """Sonido corto de confirmación (no bloquea). Se puede apagar en Ajustes > Sonidos."""
    try:
        from funciones import CONFIG_VIVA

        if not CONFIG_VIVA.get("sonidos", True):
            return
    except Exception:
        pass

    def _sonar():
        try:
            if sys.platform == "win32":
                import winsound

                for f, d in (((784, 60), (659, 90)) if grave else ((1046, 55), (1397, 80))):
                    winsound.Beep(f, d)
        except Exception:
            pass

    threading.Thread(target=_sonar, daemon=True).start()


EXT_DOC = {".pdf": 6, ".pptx": 5, ".ppt": 5, ".docx": 4, ".doc": 4, ".html": 3, ".md": 3, ".txt": 2, ".rmd": 2,
           ".sql": 1, ".r": 1, ".zip": 0, ".xlsx": 2}


class Comandos:
    def __init__(self, cfg, abrir_fn=abrir, decir_fn=print, ollama_fn=None):
        self.cfg = cfg
        self.abrir = abrir_fn
        self.decir = decir_fn
        self.ollama = ollama_fn
        self.t = cfg.get("tratamiento", "señor")
        self.uni = Path(cfg.get("carpeta_uni", ""))
        # alias -> carpeta, de más largo a más corto para que "bases de datos" gane a "bases"
        self.alias = sorted(
            ((norm(a), carpeta, a) for carpeta, als in cfg.get("asignaturas", {}).items() for a in als),
            key=lambda x: -len(x[0]),
        )
        self.apps = sorted(((norm(k), v) for k, v in cfg.get("apps", {}).items()), key=lambda x: -len(x[0]))
        self.ultimo_archivo = None
        self.ultimo_dicho = None
        self.esperando_respuesta = False
        _abrir, _decir = self.abrir, self.decir

        try:
            _u = Path(json.loads((BASE / "ultimo_archivo.json").read_text(encoding="utf-8"))["ruta"])
            self.ultimo_archivo = _u if _u.is_file() else None
        except Exception:
            pass

        def abrir_y_recordar(x):
            if isinstance(x, Path) and x.is_file():
                self.ultimo_archivo = x
                try:
                    (BASE / "ultimo_archivo.json").write_text(json.dumps({"ruta": str(x)}, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
            return _abrir(x)

        self.silencioso = cfg.get("respuestas_cortas", True)

        from discrecion import Discrecion

        self.discrecion = Discrecion(cfg)

        def decir_y_recordar(texto_con_tono):
            """Todo lo que Wiko comunica pasa por aquí: se decide si va en voz, con un ding o solo por escrito."""
            self.dichos = getattr(self, "dichos", 0) + 1  # cuenta también los ding (el cerebro sabe si ya se respondió)
            tono, texto = separar_tono(texto_con_tono)
            if not texto.strip():
                return
            forma = self.discrecion.decidir(texto, tono)
            ui = getattr(self, "ui", None)
            if ui is not None:
                ui.mensaje("wiko", texto, ding=(forma == "ding"))
            if forma != "voz":
                log(f"({forma}) {texto}")
                return ding() if forma == "ding" else None
            hablado, _ = Discrecion.resumen_hablado(texto)
            self.ultimo_dicho = texto
            return _decir((f"[{tono}] " if tono != "normal" else "") + hablado)

        self.abrir, self.decir = abrir_y_recordar, decir_y_recordar
        from funciones import Extras

        self.extras = Extras(self)

    # --- búsqueda de asignaturas y archivos
    def asignatura(self, t):
        for a, carpeta, original in self.alias:
            if re.search(rf"\b{re.escape(a)}\b", t):
                self._alias_norm = a
                return carpeta, original
        return None, None

    def archivos(self, carpeta):
        raiz = self.uni / carpeta
        if not raiz.is_dir():
            return []
        out = []
        for dp, dns, fns in os.walk(raiz):
            dns[:] = [d for d in dns if not d.startswith(".") and d not in ("node_modules", ".git", "venv")]
            for fn in fns:
                out.append(Path(dp) / fn)
        return out

    def buscar_tema(self, carpeta, n):
        pat = re.compile(rf"(tema|teoria|t)\s*0?{n}(?!\d)")
        mejores = []
        for p in self.archivos(carpeta):
            ext = p.suffix.lower()
            if ext not in EXT_DOC:
                continue
            rel = norm(str(p.relative_to(self.uni / carpeta)).replace("_", " ").replace("-", " "))
            nombre = norm(p.stem.replace("_", " ").replace("-", " "))
            if not pat.search(rel):
                continue
            score = EXT_DOC[ext] * 2
            if pat.search(nombre):
                score += 6
            if "teoria" in rel or "ppt" in rel or "apuntes" in rel:
                score += 4
            if "solucion" in rel or "ejercicio" in rel or "script" in rel:
                score -= 3
            mejores.append((score, -len(str(p)), p))
        mejores.sort(reverse=True)
        return mejores[0][2] if mejores else None

    def temas_disponibles(self, carpeta):
        nums = set()
        for p in self.archivos(carpeta):
            if p.suffix.lower() in EXT_DOC:
                for m in re.finditer(r"\btema\s*0?(\d{1,2})(?!\d)", norm(str(p.relative_to(self.uni / carpeta)).replace("_", " "))):
                    nums.add(int(m.group(1)))
        return sorted(nums)

    def buscar_apuntes(self, carpeta):
        """El PDF de apuntes/libro de la asignatura: primero uno con 'apuntes' o 'libro' en la ruta, si no el PDF más grande de la teoría."""
        candidatos = [p for p in self.archivos(carpeta) if p.suffix.lower() == ".pdf"]
        if not candidatos:
            return None

        def peso(p):
            rel = norm(str(p.relative_to(self.uni / carpeta)))
            nombre = norm(p.stem)
            extra = 5 if re.search(r"(apuntes|libro|manual|completo)", nombre) else 0
            extra += 2 if re.search(r"(apuntes|libro|manual)", rel) else 0
            extra += 1 if "teoria" in rel else 0
            extra -= 6 if re.search(r"(examen|parcial|solucion|practica|ejercicio|enunciado|convocatoria)", nombre) else 0
            try:
                tam = p.stat().st_size
            except OSError:
                tam = 0
            return (extra, tam)

        mejor = max(candidatos, key=peso)
        if peso(mejor)[0] < 5:
            # sin un PDF de apuntes completo: si hay una carpeta de apuntes con los temas sueltos, se abre esa carpeta
            carpetas = {}
            for p in candidatos:
                if re.search(r"(apuntes|teoria|temas)", norm(p.parent.name)) and re.search(r"\btema", norm(p.stem)):
                    carpetas[p.parent] = carpetas.get(p.parent, 0) + 1
            if carpetas:
                carpeta_temas, n = max(carpetas.items(), key=lambda x: x[1])
                if n >= 3:
                    return carpeta_temas
        return mejor

    def _carpetas_usuario(self, t):
        """Devuelve rutas de Escritorio, Descargas o Documentos si el usuario las menciona."""
        home = Path.home()
        rutas = []
        if re.search(r"\bescritorio\b", t):
            for p in (home / "OneDrive" / "Desktop", home / "Desktop"):
                if p.is_dir() and p not in rutas:
                    rutas.append(p)
        if re.search(r"\bdescargas\b", t):
            if (home / "Downloads").is_dir():
                rutas.append(home / "Downloads")
        if re.search(r"\bdocumentos\b", t):
            for p in (home / "OneDrive" / "Documents", home / "Documents"):
                if p.is_dir() and p not in rutas:
                    rutas.append(p)
        return rutas

    def buscar_libre(self, t, carpeta=None):
        """Busca un archivo en Escritorio/Descargas/Documentos (si se piden) o en la uni y el escritorio."""
        stop = {
            "el", "la", "los", "las", "de", "del", "un", "una", "abre", "abreme", "abrir",
            "pon", "ponme", "me", "mi", "mis", "en", "y", "archivo", "documento", "fichero",
            "por", "favor", "porfa", "imprime", "imprimeme", "imprimir", "doble", "cara",
            "caras", "dos", "ambas", "escritorio", "descargas", "documentos", "esta", "estan",
            "que", "tengo", "llama", "llaman", "se", "puedes", "quiero", "a", "lo", "al",
            "ensename", "muestrame", "ver", "lanza", "con"
        }
        palabras = [w for w in t.split() if w not in stop and len(w) > 2]
        if not palabras:
            return None

        rutas_extra = self._carpetas_usuario(t)
        candidatos = []

        # 1. Si mencionó escritorio/descargas/documentos, buscar ahí primero
        for raiz in rutas_extra:
            try:
                for p in raiz.iterdir():
                    if p.is_file() and p.suffix.lower() in EXT_DOC:
                        candidatos.append((p, 10))
            except OSError:
                pass

        # 2. Si no pidió una carpeta concreta (o no había candidatos ahí), buscar en la uni y en el escritorio
        if not candidatos:
            carpetas = [carpeta] if carpeta else ([d.name for d in self.uni.iterdir() if d.is_dir()] if self.uni.is_dir() else [])
            for c in carpetas:
                for p in self.archivos(c):
                    if p.suffix.lower() in EXT_DOC:
                        candidatos.append((p, 0))
            for esc in (Path.home() / "OneDrive" / "Desktop", Path.home() / "Desktop"):
                if esc.is_dir():
                    try:
                        for p in esc.iterdir():
                            if p.is_file() and p.suffix.lower() in EXT_DOC:
                                candidatos.append((p, 0))
                    except OSError:
                        pass

        mejores = []
        for p, bonus in candidatos:
            nombre = norm(p.stem.replace("_", " ").replace("-", " "))
            aciertos = sum(1 for w in palabras if w in nombre)
            if aciertos:
                mejores.append((aciertos, bonus, EXT_DOC[p.suffix.lower()], -len(str(p)), p))
        mejores.sort(reverse=True)
        return mejores[0][4] if mejores and mejores[0][0] >= max(1, len(palabras) // 2) else None

    # --- UBUVirtual (usa el token que guarda el conector de Claude)
    def pendientes(self):
        import requests

        tok_file = Path.home() / ".ubuvirtual-mcp" / "token.json"
        if not tok_file.exists():
            return self.decir(f"No tengo acceso a UBUVirtual, {self.t}. Inicie sesión desde Claude primero.")
        token = json.loads(tok_file.read_text(encoding="utf-8"))["token"]
        now = int(time.time())
        r = requests.post(
            "https://ubuvirtual.ubu.es/webservice/rest/server.php",
            data={"wstoken": token, "wsfunction": "core_calendar_get_action_events_by_timesort",
                  "moodlewsrestformat": "json", "timesortfrom": now, "timesortto": now + 14 * 86400, "limitnum": 10},
            timeout=15,
        ).json()
        if isinstance(r, dict) and r.get("exception"):
            return self.decir(f"Mi acceso a UBUVirtual ha caducado, {self.t}. Inicie sesión de nuevo desde Claude.")
        evs = r.get("events", [])
        if not evs:
            return self.decir(f"No tiene nada pendiente en las próximas dos semanas, {self.t}.")
        dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
        partes = []
        for e in evs[:5]:
            d = datetime.fromtimestamp(e["timesort"])
            asig = (e.get("course") or {}).get("fullname", "")
            asig = re.sub(r"\s*\(.*?\)\s*", " ", asig).strip().capitalize()
            partes.append(f"{e['name']}, de {asig}, el {dias[d.weekday()]} {d.day}")
        self.decir(f"Tiene {len(evs)} cosas pendientes, {self.t}. " + ". ".join(partes) + ".")

    # --- intérprete
    def ejecutar(self, texto):
        t = norm(texto)
        # lo que Whisper a veces escribe cuando se dice "imprímeme" o "ábreme"
        t = re.sub(r"^(?:aprime\w*|aprim\w*|imprem\w*|emprim\w*|domeme|imprimeme|imprimemelo|imprimelos|imprimelo)\b", "imprime", t)
        t = re.sub(r"\b(?:quiero que (?:me )?(?:los|lo|la|las) )?imprimas\b", "imprime", t)
        t = re.sub(r"^(?:abrirme|abreme|abrime|abrame|habreme)\b", "abreme", t)
        t = t.strip()
        log(f"orden: {t}")
        self.esperando_respuesta = False
        if not t:
            return self.decir(f"¿Sí, {self.t}?")
        self.extras.mem.registrar(t)
        if self.extras.ejecutar(t):
            return

        if re.search(r"\b(que hora es|dime la hora|la hora)\b", t):
            n = datetime.now()
            return self.decir(f"Son las {n.hour} y {n.minute:02d}, {self.t}." if n.minute else f"Son las {n.hour} en punto, {self.t}.")
        if re.search(r"\b(que dia es|que fecha|dia es hoy)\b", t):
            n = datetime.now()
            meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                     "noviembre", "diciembre"]
            dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
            return self.decir(f"Hoy es {dias[n.weekday()]}, {n.day} de {meses[n.month - 1]}, {self.t}.")
        if re.search(r"\b(pendiente|pendientes|entregas|tareas|examenes|que tengo)\b", t):
            try:
                return self.pendientes()
            except Exception as e:
                log(f"pendientes: {e}")
                return self.decir(f"No he podido consultar UBUVirtual, {self.t}.")

        m = re.search(r"\bbusca(?:me)? (.+?) en (google|youtube)\b", t)
        if m:
            from urllib.parse import quote_plus
            q = quote_plus(m.group(1))
            url = f"https://www.youtube.com/results?search_query={q}" if m.group(2) == "youtube" else f"https://www.google.com/search?q={q}"
            self.abrir(url)
            return self.decir(f"Buscando {m.group(1)} en {m.group(2)}, {self.t}.")

        carpeta_dicha, _ = self.asignatura(t)
        n_tema = numero_tema(t) or numero_tema(re.sub(r"\b(y )?ahora (el|la) ", "tema ", t))
        if carpeta_dicha:
            self.ultima_asignatura = (carpeta_dicha, self.asignatura(t)[1])
        if n_tema and not carpeta_dicha and getattr(self, "ultima_asignatura", None) and not re.search(r"\bimprim", t):
            t = f"{t} de {self.ultima_asignatura[1]}"
            t = norm(t)
        if n_tema and re.search(r"\btema\b|\bahora (el|la)\b", t) and not re.search(r"\b(abre|abreme|imprim\w*|explica\w*|resume\w*|que es|de que)\b", t):
            t = "abre " + t

        # Si el usuario da seguimiento diciendo dónde está el archivo ("está en escritorio y se llama...")
        if re.search(r"\b(esta|estan) en (?:el )?(escritorio|descargas|documentos)\b", t) and not re.search(r"\b(abre|abreme|abrir|imprim\w*)\b", t):
            f = self.buscar_libre(t)
            if f:
                self.abrir(f)
                return self.decir(f"Abriendo {f.stem.replace('_', ' ')}, {self.t}.")

        if re.search(r"\b(abre|abreme|abrir|ensename|muestrame|pon|ponme|quiero ver|lanza)\b", t):
            # Si menciona explícitamente Escritorio, Descargas o Documentos, buscar ahí primero
            if re.search(r"\b(escritorio|descargas|documentos)\b", t):
                f = self.buscar_libre(t)
                if f:
                    self.abrir(f)
                    return self.decir(f"Abriendo {f.stem.replace('_', ' ')}, {self.t}.")

            carpeta, alias = self.asignatura(t)
            n = numero_tema(t) or n_tema
            if carpeta and n:
                f = self.buscar_tema(carpeta, n)
                if f:
                    self.abrir(f)
                    return self.decir(f"Abriendo el tema {n} de {alias}, {self.t}.")
                hay = self.temas_disponibles(carpeta)
                if hay:
                    rango = f"del {hay[0]} al {hay[-1]}" if len(hay) > 2 and hay[-1] - hay[0] + 1 == len(hay) else ", ".join(map(str, hay[:12]))
                    return self.decir(f"No tiene el tema {n} de {alias} descargado, {self.t}. Tiene {rango}.")
                return self.decir(f"No encuentro el tema {n} de {alias} en su carpeta, {self.t}.")
            if carpeta and re.search(r"\b(apuntes|libro)\b", t):
                f = self.buscar_apuntes(carpeta)
                if f:
                    self.abrir(f)
                    return self.decir(f"Aquí tiene los apuntes de {alias}, {self.t}.")
            if carpeta and re.search(r"\b(apuntes|teoria|libro)\b", t):
                teoria = self.uni / carpeta / "UBUVirtual" / "1 Teoria"
                self.abrir(teoria if teoria.is_dir() else self.uni / carpeta)
                return self.decir(f"Aquí tiene la teoría de {alias}, {self.t}.")
            if carpeta and re.search(r"\b(carpeta|asignatura)\b", t):
                self.abrir(self.uni / carpeta)
                return self.decir(f"Abriendo la carpeta de {alias}, {self.t}.")
            from apps import abrir_juego_riot

            if re.search(r"\b(abre|abreme|inicia|lanza|pon|juega|arranca)\b", t):
                juego = abrir_juego_riot(t, lambda: self.decir(f"El cliente de Riot está abierto, {self.t}; dele a Jugar."))
                if juego:
                    return self.decir(f"Abriendo {'League of Legends' if juego == 'league_of_legends' else 'el juego'}, {self.t}.")
            for nombre, destino in self.apps:
                if re.search(rf"\b{re.escape(nombre)}\b", t):
                    self.abrir(destino)
                    return self.decir(f"Abriendo {nombre}, {self.t}.")
            if carpeta:
                f = self.buscar_libre(re.sub(rf"\b{re.escape(self._alias_norm)}\b", " ", t), carpeta)
                if f:
                    self.abrir(f)
                    return self.decir(f"Abriendo {f.stem.replace('_', ' ')}, {self.t}.")
                self.abrir(self.uni / carpeta)
                return self.decir(f"Le abro la carpeta de {alias}, {self.t}.")
            f = self.buscar_libre(t)
            if f:
                self.abrir(f)
                return self.decir(f"Abriendo {f.stem.replace('_', ' ')}, {self.t}.")
            return self.decir(f"No sé qué abrir, {self.t}. Pruebe con el nombre de la asignatura, el archivo o la aplicación.")

        if VERBOS_ACCION.match(t):
            return self.no_se_hacer(t)
        if self.ollama:
            resp = self.ollama(texto)
            if re.search(r"NO[_\s]?SE[_\s]?HACER", resp, re.I):
                return self.no_se_hacer(t)
            return self.decir(resp)
        return self.decir(f"No le he entendido, {self.t}.")

    def no_se_hacer(self, t):
        self.extras.mem.apuntar_deseo(t)
        self.decir(random.choice([
            f"Eso todavía no sé hacerlo, {self.t}. Lo apunto en mi lista de cosas por aprender.",
            f"Aún no tengo esa habilidad, {self.t}, pero la dejo apuntada para aprenderla.",
        ]))

    def saludo(self):
        """Respuesta al oír solo el nombre. Si a esta hora suele pedir algo, se lo propone."""
        base = random.choice([f"¿Sí, {self.t}?", f"Dígame, {self.t}.", f"A su servicio, {self.t}.", f"Le escucho, {self.t}."])
        c = self.extras.mem.costumbre()
        if not c:
            return self.decir(base)
        self.extras.pedir_confirmacion(f"{base[:-1]}. ¿Quiere lo de siempre a esta hora: {c}?", lambda: self.ejecutar(c))


# ---------------------------------------------------------------- conversación (Ollama, gratis y local)


class Conversacion:
    def __init__(self, cfg):
        o = cfg.get("ollama", {})
        self.url = o.get("url", "http://localhost:11434").rstrip("/")
        self.modelo = o.get("modelo", "qwen2.5:7b")
        self.t = cfg.get("tratamiento", "señor")
        self.historial = []
        self.sistema = (
            f"Eres {cfg.get('nombre', 'Jarvis')}, un asistente personal de voz con la personalidad de un mayordomo británico "
            f"elegante, leal y con un toque de humor seco. Llamas al usuario '{self.t}'. Es Benjamin, estudiante de "
            "Ingeniería de la Salud en la Universidad de Burgos. Respondes SIEMPRE en español de España, de forma breve "
            "(una a tres frases), porque tu respuesta se lee en voz alta: nada de listas, emojis, markdown ni código. "
            "Habla con naturalidad, como una persona cercana y lista, no como un manual. Si te pregunta algo de sus "
            "asignaturas, explícalo claro y con un ejemplo corto. Si no sabes algo, dilo con elegancia. "
            "IMPORTANTE: tú solo puedes conversar. Si te piden HACER algo en el ordenador, el móvil o internet "
            "(enviar un mensaje, abrir o cambiar algo, comprar, llamar...), responde únicamente con la palabra NO_SE_HACER."
        )

    def __call__(self, texto):
        import requests

        self.historial = (self.historial + [{"role": "user", "content": texto}])[-8:]
        try:
            r = requests.post(
                f"{self.url}/api/chat",
                json={"model": self.modelo, "stream": False, "options": {"num_predict": 200},
                      "messages": [{"role": "system", "content": self.sistema}] + self.historial},
                timeout=90,
            )
            r.raise_for_status()
            resp = r.json()["message"]["content"].strip()
        except Exception as e:
            log(f"ollama: {e}")
            return f"Mi módulo de conversación no responde, {self.t}. Compruebe que Ollama está abierto."
        resp = re.sub(r"[*_#`>]", "", resp)
        self.historial.append({"role": "assistant", "content": resp})
        return resp


# ---------------------------------------------------------------- voz


# tono -> (velocidad %, tono Hz, volumen %, indicación para la voz de Gemini)
TONOS = {
    "normal":      (0, 0, 0, "con tono natural y cercano"),
    "profesional": (-3, -2, 0, "con tono formal y profesional"),
    "alegre":      (7, 5, 5, "con tono alegre y animado, sonriendo"),
    "serio":       (-6, -5, 0, "con tono serio y sobrio"),
    "urgente":     (14, 4, 10, "con tono urgente y firme, sin gritar"),
    "tranquilo":   (-10, -3, -5, "con tono tranquilo, pausado y relajado"),
}
_TONO_RE = re.compile(r"^\s*\[(" + "|".join(TONOS) + r")\]\s*", re.I)


def separar_tono(texto):
    """'[alegre] ¡Hecho!' -> ('alegre', '¡Hecho!')."""
    m = _TONO_RE.match(texto or "")
    return (m.group(1).lower(), texto[m.end():]) if m else ("normal", texto or "")


def _mas(base, delta, unidad):
    try:
        v = int(str(base).replace(unidad, "")) + delta
    except Exception:
        v = delta
    return f"{v:+d}{unidad}"


class Voz:
    def __init__(self, cfg):
        self.voz = cfg.get("voz", "es-ES-AlvaroNeural")
        self.tono = cfg.get("tono", "+0Hz")
        self.vel = cfg.get("velocidad", "+0%")
        self.hablando = threading.Event()
        self._mixer = None
        self._lock = threading.Lock()
        self.cfg = cfg
        self.motor = cfg.get("motor_voz", "edge")
        self.mudo = False  # silencio instantáneo: escribe en la ventana pero no habla

    def _mixer_ok(self):
        if self._mixer is None:
            os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
            import pygame

            pygame.mixer.init()
            self._mixer = pygame.mixer
        return self._mixer

    def decir(self, texto):
        with self._lock:
            self._decir(texto)

    def _voz_gemini(self, texto):
        """Voz de Gemini (más natural). Devuelve True si ha sonado."""
        g = getattr(self, "gemini", None)
        if not (g and g.listo):
            return False
        import base64
        import wave

        if not getattr(self, "modelo_tts", None):
            from cerebro import PREFERENCIA_VOZ

            self.modelo_tts = g.elegir(PREFERENCIA_VOZ, self.cfg.get("gemini_modelo_voz", "auto"),
                                       excluir=("image", "live", "embedding", "robotics", "omni"))
        estilo = self.cfg.get("estilo_voz", "Habla en español de España, con voz masculina serena, cálida y elegante, "
                                            "como un mayordomo británico cercano, a ritmo natural")
        if getattr(self, "_tono", "normal") != "normal":
            estilo += ", " + TONOS[self._tono][3]
        cuerpo = {"contents": [{"parts": [{"text": f"{estilo}: {texto}"}]}],
                  "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                      "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.cfg.get("voz_gemini", "Charon")}}}}}
        r = g.generar(self.modelo_tts, cuerpo, timeout=25)
        datos = next((p["inlineData"]["data"] for p in r["candidates"][0]["content"]["parts"] if "inlineData" in p), None)
        if not datos:
            return False
        fd, wav = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        with wave.open(wav, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(base64.b64decode(datos))
        mx = self._mixer_ok()
        mx.music.load(wav)
        mx.music.set_volume(self._volumen())
        mx.music.play()
        while mx.music.get_busy():
            time.sleep(0.05)
        mx.music.unload()
        os.remove(wav)
        return True

    def _volumen(self):
        return max(0.05, min(1.0, int(self.cfg.get("volumen_voz", 100)) / 100))

    def _decir(self, texto):
        tono, texto = separar_tono(texto)
        self._tono = tono if self.cfg.get("voz_emocional", True) else "normal"
        print(f"Wiko: {texto}")
        log(f"dice{'' if self._tono == 'normal' else ' [' + self._tono + ']'}: {texto}")
        if self.mudo or not texto.strip():
            return
        self.hablando.set()
        ui = getattr(self, "ui", None)
        if ui is not None:
            ui.estado("hablando", "Hablando…")
        try:
            if getattr(self, "motor", "edge") == "gemini":
                try:
                    if self._voz_gemini(texto):
                        return
                except Exception as e:
                    log(f"voz de Gemini falló ({e}); uso la normal")
            try:
                self._decir_por_frases(texto)
            except Exception as e:
                log(f"edge-tts falló ({e}); uso la voz de Windows")
                if sys.platform == "win32":
                    t = texto.replace("'", "''")
                    subprocess.run(
                        ["powershell", "-NoProfile", "-Command",
                         "Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                         f"$s.Rate=0; $s.Speak('{t}')"],
                        creationflags=0x08000000,
                    )
        finally:
            time.sleep(0.25)
            self.hablando.clear()
            oido = getattr(self, "oido", None)
            if oido is not None:
                oido.estado_ui()

    def _sintetizar(self, trozo):
        import asyncio

        import edge_tts

        fd, mp3 = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        dv, dt, dvol, _ = TONOS[self._tono]
        vel = _mas(self.cfg.get("velocidad_voz", self.vel), dv, "%")
        asyncio.run(edge_tts.Communicate(trozo, self.voz, rate=vel, pitch=_mas(self.tono, dt, "Hz"),
                                         volume=f"{dvol:+d}%").save(mp3))
        return mp3

    def _decir_por_frases(self, texto):
        """Empieza a hablar con la primera frase mientras prepara las siguientes (no espera a tener todo el audio)."""
        trozos, actual = [], ""
        for frase in re.split(r"(?<=[.!?;:])\s+", texto.strip()):
            if actual and (len(actual) >= 20 if not trozos else len(actual) + len(frase) > 260):  # la 1.ª frase sola: empieza antes
                trozos.append(actual)
                actual = frase
            else:
                actual = f"{actual} {frase}".strip()
        if actual:
            trozos.append(actual)
        self._callado = False
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as ex:
            futuros = [ex.submit(self._sintetizar, trozos[0])]
            for i in range(len(trozos)):
                if i + 1 < len(trozos):
                    futuros.append(ex.submit(self._sintetizar, trozos[i + 1]))  # el siguiente se prepara mientras suena este
                mp3 = futuros[i].result()
                try:
                    if self._callado:
                        continue
                    mx = self._mixer_ok()
                    mx.music.load(mp3)
                    mx.music.set_volume(self._volumen())
                    mx.music.play()
                    while mx.music.get_busy():
                        time.sleep(0.05)
                    mx.music.unload()
                finally:
                    try:
                        os.remove(mp3)
                    except OSError:
                        pass

    def callar(self):
        self._callado = True
        try:
            if self._mixer:
                self._mixer.music.stop()
        except Exception:
            pass


# ---------------------------------------------------------------- transcripción precisa (Whisper local)

ALUCINACIONES = re.compile(
    r"(subtitul|amara|suscribe|gracias por ver|gracias por su atencion|nos vemos en el proximo|like y|"
    r"no olvides|www|\.com|musica|aplausos)", re.I)


def _ram_mb():
    try:
        import psutil

        return psutil.Process(os.getpid()).memory_info().rss / 2**20
    except Exception:
        return 0


class Transcriptor:
    """Whisper local. Con gráfica NVIDIA usa el modelo grande (large-v3-turbo), el más preciso;
    si no hay gráfica o falla, el modelo 'small' en la CPU."""

    def __init__(self, cfg):
        self.ok = False
        self.cfg = cfg
        nombre = cfg.get("nombre", "Wiko")
        self.prompt = cfg.get("whisper_pista") or (
            f"{nombre}, ábreme el tema dos de Bases de Datos. {nombre}, imprímeme los apuntes de Bases de Datos a doble cara. "
            "Bioestadística, Genética Molecular, Metodología de la Programación, Estructura y Función, UBUVirtual. "
            "Escritorio, Descargas, temporizador, modo estudio, apunta, Spotify, pon el DJ, Bad Bunny, Quevedo."
        )
        self.hotwords = f"{nombre} imprímeme ábreme apuntes escritorio doble cara Spotify DJ Bases de Datos Bioestadística Genética UBUVirtual Beñat"
        if not cfg.get("whisper", True):
            return
        try:
            self._preparar_cuda()
            from faster_whisper import WhisperModel

            self.WhisperModel = WhisperModel
        except Exception as e:
            log(f"Whisper no disponible ({e}); uso solo Vosk. Ejecuta actualizar.bat para instalarlo.")
            return
        self.disponible = True
        self.m = None
        self.cargando = True
        # se carga en segundo plano: mientras tanto Wiko ya escucha (con Vosk, algo menos preciso)
        threading.Thread(target=self._cargar_fondo, daemon=True).start()

    def _cargar_fondo(self):
        self._abandonado = False
        if not VENTANA_LISTA.is_set():
            # espera a que la ventana esté abierta (cargar CUDA antes la congela); mientras, escucha Vosk
            self.esperando_ventana = True
            if not VENTANA_LISTA.wait(180):
                log("la ventana no avisa de que está abierta; cargo Whisper igualmente")
            self.esperando_ventana = False
            time.sleep(3)
        t0 = time.time()
        try:
            hilo = threading.Thread(target=self._cargar, daemon=True)
            hilo.start()
            hilo.join(90)
            if hilo.is_alive():
                # la gráfica se ha quedado colgada: ese hilo se abandona y Whisper pasa al procesador
                self._abandonado = True
                log("Whisper no termina de cargar en la gráfica tras 90 s: uso el procesador")
                self.cfg["whisper_gpu"] = False
                self._cargar_cpu()
        finally:
            self.cargando = False
            log(f"Whisper listo en {time.time() - t0:.0f} s (hasta entonces escuchaba con Vosk)")

    def _cargar_cpu(self):
        try:
            raiz = getattr(self, "raiz_modelos", BASE / "whisper")
            m = self.WhisperModel(self._ruta_local(raiz, "small") or "small", device="cpu", compute_type="int8",
                                  cpu_threads=max(2, min(8, (os.cpu_count() or 4) - 2)), download_root=str(raiz))
            self.m, self.ok, self.dispositivo, self.nombre_modelo = m, True, "cpu", "small"
            log("Whisper 'small' cargado en la CPU")
        except Exception as e:
            log(f"Whisper tampoco carga en la CPU: {e}")
            self.disponible = False

    @staticmethod
    def _carpeta_modelos():
        """Los modelos (1,6 GB) viven fuera de OneDrive: OneDrive los sincroniza y, con
        'archivos a petición', los quita del disco y hay que bajarlos otra vez al cargar."""
        local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Wiko" / "whisper"
        local.mkdir(parents=True, exist_ok=True)
        viejo = BASE / "whisper"
        if viejo.is_dir():
            import shutil

            for d in viejo.glob("models--*"):
                destino = local / d.name
                if not list(destino.glob("snapshots/*/model.bin")) and list(d.glob("snapshots/*/model.bin")):
                    t0 = time.time()
                    log(f"copio {d.name} fuera de OneDrive (solo esta vez)…")
                    shutil.copytree(d, destino, dirs_exist_ok=True)
                    log(f"copiado en {time.time() - t0:.0f} s")
        return local

    @staticmethod
    def _ruta_local(raiz, nombre_m):
        """Carpeta del modelo ya descargado, para cargarlo sin preguntar a internet."""
        for snap in raiz.glob("models--*/snapshots/*"):
            if (snap / "model.bin").is_file() and snap.parts[-3].lower().endswith(nombre_m.lower()):
                return str(snap)
        return None

    def _cargar(self):
        cfg = self.cfg
        antes = _ram_mb()
        self.ok = False
        modelo = cfg.get("whisper_modelo", "auto")
        try:
            raiz = self._carpeta_modelos()
        except Exception as e:
            log(f"no pude preparar la carpeta local de modelos ({e}); uso la de siempre")
            raiz = BASE / "whisper"
        self.raiz_modelos = raiz
        pre = globals().get("_WHISPER_PRECARGADO")
        if pre is not None:
            globals()["_WHISPER_PRECARGADO"] = None  # solo la primera vez; si se libera, se recarga normal
            self.m, (self.dispositivo, self.nombre_modelo) = pre[0], pre[1:]
            self.ok = True
            log(f"Whisper '{self.nombre_modelo}' ya estaba cargado en {'la gráfica' if self.dispositivo == 'cuda' else 'la CPU'}")
            return
        intentos = []
        if cfg.get("whisper_gpu", True):
            intentos.append(("large-v3-turbo" if modelo == "auto" else modelo, "cuda", "int8_float16"))
        intentos.append(("small" if modelo == "auto" else modelo, "cpu", "int8"))
        for nombre_m, disp, tipo in intentos:
            try:
                t0 = time.time()
                hilos = max(2, min(8, (os.cpu_count() or 4) - 2))
                ruta = self._ruta_local(raiz, nombre_m)
                if ruta:
                    os.environ["HF_HUB_OFFLINE"] = "1"  # ya está en disco: nada de comprobar en internet
                m = self.WhisperModel(ruta or nombre_m, device=disp, compute_type=tipo, cpu_threads=hilos,
                                      download_root=str(raiz))
                # prueba real: un segundo de silencio
                import numpy as np

                list(m.transcribe(np.zeros(16000, dtype=np.float32), language="es")[0])
                if getattr(self, "_abandonado", False):
                    return  # tardó demasiado y ya se está usando el procesador
                self.m, self.ok, self.dispositivo, self.nombre_modelo = m, True, disp, nombre_m
                self.ram_mb = max(0, _ram_mb() - antes)
                log(f"Whisper '{nombre_m}' cargado en {'la gráfica' if disp == 'cuda' else 'la CPU'} "
                    f"en {time.time() - t0:.1f} s (+{self.ram_mb:.0f} MB RAM)")
                break
            except Exception as e:
                log(f"Whisper '{nombre_m}' en {disp} no funciona: {e}")
        if not self.ok:
            self.disponible = False  # no se reintenta en cada frase

    def liberar(self):
        """Suelta el modelo (libera la gráfica/RAM). Se vuelve a cargar solo cuando haga falta."""
        if getattr(self, "m", None) is not None:
            self.m = None
            self.ok = False
            import gc

            gc.collect()
            log("Whisper liberado (gráfica libre)")

    @property
    def cargado(self):
        return getattr(self, "m", None) is not None

    @staticmethod
    def _preparar_cuda():
        """Hace visibles las DLL de CUDA instaladas con pip (nvidia-cublas-cu12, nvidia-cudnn-cu12)."""
        if sys.platform != "win32":
            return
        import site

        for sp in site.getsitepackages():
            for sub in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
                d = Path(sp) / "nvidia" / sub / "bin"
                if d.is_dir():
                    os.add_dll_directory(str(d))
                    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")

    def _pasar_a_cpu(self, error):
        log(f"la gráfica ha fallado ({error}); paso Whisper a la CPU")
        try:
            raiz = getattr(self, "raiz_modelos", BASE / "whisper")
            self.m = self.WhisperModel(self._ruta_local(raiz, "small") or "small", device="cpu", compute_type="int8",
                                       cpu_threads=max(2, min(8, (os.cpu_count() or 4) - 2)),
                                       download_root=str(raiz))
            self.dispositivo = "cpu"
        except Exception as e:
            log(f"tampoco en CPU: {e}")
            self.ok = False

    def __call__(self, pcm16):
        if getattr(self, "disponible", False) and not self.cargado and not getattr(self, "cargando", False):
            # se había liberado (juego / modo gaming): se recarga en segundo plano y esta frase va con Vosk
            self.cargando = True
            threading.Thread(target=self._cargar_fondo, daemon=True).start()
            return None
        if getattr(self, "cargando", False) or not self.cargado:
            return None  # aún cargando: la frase la entiende Vosk
        if not self.ok or len(pcm16) < 16000 * 2 * 0.3:  # menos de 0,3 s: nada que transcribir
            return None
        import numpy as np

        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        for intento in range(2):
            try:
                t0 = time.time()
                segs, _ = self.m.transcribe(audio, language="es", beam_size=5, initial_prompt=self.prompt,
                                            hotwords=self.hotwords, condition_on_previous_text=False,
                                            vad_filter=False, without_timestamps=True)
                partes = [sg.text for sg in segs if sg.no_speech_prob < 0.6 and sg.avg_logprob > -1.2]
                texto = " ".join(partes).strip()
                self.ultimo_texto = texto
                log(f"whisper {self.dispositivo} ({time.time() - t0:.1f}s)")
                if not texto or ALUCINACIONES.search(norm(texto)):
                    return ""
                return texto
            except Exception as e:
                if intento == 0 and getattr(self, "dispositivo", "") == "cuda":
                    self._pasar_a_cpu(e)
                    continue
                log(f"whisper falló: {e}")
                return None


# ---------------------------------------------------------------- escucha


class Oido:
    def __init__(self, cfg, voz, comandos):
        self.cfg = cfg
        self.voz = voz
        self.comandos = comandos
        self.activas = [norm(w) for w in cfg.get("palabras_activacion", ["jarvis"])]
        # lo que el reconocedor general suele entender en lugar del nombre, al principio de la frase
        confusiones = [norm(w) for w in cfg.get("confusiones_nombre", ["at las", "a las", "las", "atlas", "el las", "tlas", "jarvis", "par bis"])]
        self.patron_confusiones = r"^(" + "|".join(re.escape(c) for c in sorted(confusiones, key=len, reverse=True)) + r")\b\s*"
        self.pausado = threading.Event()
        self.salir = threading.Event()
        self.sesion_hasta = 0.0
        self.DURACION = float(cfg.get("segundos_conversacion", 40))
        self.asistente = None  # lo pone el Asistente
        self.ui = None
        self.q = queue.Queue()

    def _cb(self, indata, frames, t, status):
        b = bytes(indata)
        try:
            import array

            a = array.array("h", b)
            pico = max(abs(min(a)), abs(max(a))) if a else 0
            self.pico = max(getattr(self, "pico", 0), pico)
            self.nivel = pico  # nivel instantáneo (para las ondas de la ventana)
            # si el usuario habla por encima mientras Wiko habla, Wiko se calla (mejor con cascos)
            if self.voz.hablando.is_set() and self.cfg.get("interrumpir_al_hablar", True):
                self._fuertes = getattr(self, "_fuertes", 0) + 1 if pico > int(self.cfg.get("umbral_interrupcion", 9000)) else 0
                if self._fuertes >= 2:
                    self._fuertes = 0
                    self.voz.callar()
                    log("me callo: el usuario está hablando")
        except Exception:
            pass
        if not self.voz.hablando.is_set() and not self.pausado.is_set():
            self.q.put(b)

    def _elegir_microfono(self, sd):
        """Devuelve el índice del micrófono a usar (config 'microfono' = parte de su nombre) y lo registra."""
        try:
            disp = sd.query_devices()
            entradas = [(i, d["name"]) for i, d in enumerate(disp) if d.get("max_input_channels", 0) > 0]
            log("micrófonos: " + " | ".join(f"{i}: {n}" for i, n in entradas))
            buscado = norm(self.cfg.get("microfono", ""))
            if buscado:
                for i, n in entradas:
                    if buscado in norm(n):
                        log(f"uso el micrófono elegido: {n}")
                        return i
                log(f"no encuentro un micrófono que contenga '{buscado}'; uso el predeterminado")
            i = sd.default.device[0]
            log(f"uso el micrófono predeterminado: {disp[i]['name'] if i is not None and i >= 0 else '?'}")
        except Exception as e:
            log(f"no pude listar micrófonos: {e}")
        return None

    def _vigilar_nivel(self):
        """Registra el volumen que llega y avisa si el micro está mudo."""
        avisado = False
        while not getattr(self, "mic_abierto_desde", None) and not self.salir.is_set():
            time.sleep(1)  # se cuenta desde que el micrófono está abierto de verdad (antes daba falsas alarmas al arrancar)
        inicio = self.mic_abierto_desde or time.time()
        while not self.salir.is_set():
            time.sleep(10)
            pico = getattr(self, "pico", 0)
            self.pico = 0
            self.pico_max = max(getattr(self, "pico_max", 0), pico)
            if time.time() - inicio < 120:
                log(f"nivel del micro (pico 0-32767): {pico}")
            # solo avisa si en los primeros 30 s no ha llegado NUNCA sonido (micro apagado o silenciado)
            if self.pico_max < 150 and not avisado and 20 < time.time() - inicio < 40 and not self.pausado.is_set():
                avisado = True
                self.voz.decir(
                    f"No me llega sonido del micrófono, {self.comandos.t}. Revise en Windows que el micrófono "
                    "correcto es el predeterminado y que las aplicaciones de escritorio tienen permiso para usarlo."
                )

    def bucle(self):
        """Escucha; si algo falla al arrancar (micrófono ocupado, modelo...), lo apunta y lo reintenta en vez de cerrar Wiko."""
        import traceback

        self.etapa, self.error_arranque = "Preparando el oído…", None
        intento = 0
        while intento < 3:
            intento += 1
            t0 = time.time()
            try:
                return self._bucle()
            except Exception as e:
                if time.time() - t0 > 120:
                    intento = 1  # llevaba rato funcionando: es un fallo nuevo, no del arranque
                log(f"el oído ha fallado (intento {intento}): {e}\n{traceback.format_exc()}")
                self.error_arranque = str(e) or e.__class__.__name__
                self.etapa = f"Algo ha fallado: {self.error_arranque[:120]}. Reintentando…"
                if self.salir.wait(3):
                    return
        self.etapa = f"No he podido abrir el micrófono: {self.error_arranque[:150]}"
        log("el oído no arranca tras 3 intentos; Wiko sigue abierto para poder escribirle")
        self.salir.wait()  # sigue vivo (chat por texto, icono) en vez de cerrarse

    def _bucle(self):
        import sounddevice as sd
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        self.etapa = "Cargando el reconocimiento de voz…"
        model = Model(str(BASE / "modelo"))
        rec = KaldiRecognizer(model, 16000)
        self.etapa = "Preparando Whisper (el oído preciso)…"
        whisper = Transcriptor(self.cfg)
        frase_audio = bytearray()
        # segundo oído: solo distingue el nombre del asistente frente a "cualquier otra cosa".
        try:
            oido_nombre = KaldiRecognizer(model, 16000, json.dumps(self.activas + ["[unk]"]))
        except Exception as e:
            log(f"sin oído dedicado al nombre: {e}")
            oido_nombre = None
        self.etapa = "Buscando el micrófono…"
        dispositivo = self._elegir_microfono(sd)
        self.dispositivo = dispositivo
        threading.Thread(target=self._vigilar_nivel, daemon=True).start()
        self.sesion_hasta = 0.0  # mientras dure, no hace falta decir el nombre
        DURACION = self.DURACION
        RUIDO = {"la", "el", "y", "a", "e", "o", "eh", "ah", "mm", "un", "de", "que", "en", "se", "lo", "no", "si"}
        CONFIRMACIONES = {"si", "no", "vale", "claro", "cancela", "adelante", "hazlo", "confirmo", "ok"}
        self.whisper = whisper
        primera = True
        while not self.salir.is_set():
            if self.pausado.is_set():
                # en pausa el micrófono se cierra (Windows deja de marcarlo en uso) y, jugando, se libera la gráfica
                if whisper.cargado and (getattr(self, "por_juego", False) or getattr(self, "liberar_gpu", False)):
                    whisper.liberar()
                self.salir.wait(0.5)
                continue
            if getattr(self, "liberar_gpu", False) and whisper.cargado and not (time.time() < self.sesion_hasta):
                whisper.liberar()
            with sd.RawInputStream(samplerate=16000, blocksize=8000, dtype="int16", channels=1, callback=self._cb,
                                   device=dispositivo):
                log("micrófono abierto")
                self.etapa = "Micrófono listo"
                def _cancelar_chivato():
                    # el chivato sigue hasta que la ventana principal se ha abierto (para pillar cuelgues ahí)
                    VENTANA_LISTA.wait(300)
                    try:
                        import faulthandler

                        faulthandler.cancel_dump_traceback_later()
                    except Exception:
                        pass

                threading.Thread(target=_cancelar_chivato, daemon=True).start()
                self.mic_abierto_desde = getattr(self, "mic_abierto_desde", None) or time.time()
                if primera:
                    primera = False
                    if self.comandos.discrecion.nivel == "normal":
                        self.voz.decir(f"{self.cfg.get('nombre', 'Wiko')} en línea.")
                    else:
                        ding()  # al arrancar no hace falta hablar
                while not self.salir.is_set():
                    if self.pausado.is_set():
                        log("micrófono cerrado (pausa)")
                        break
                    try:
                        data = self.q.get(timeout=0.5)
                    except queue.Empty:
                        if self.sesion_hasta and time.time() > self.sesion_hasta:
                            self.sesion_hasta = 0
                            self.estado_ui()
                            if getattr(self, "liberar_gpu", False) and whisper.cargado:
                                whisper.liberar()  # modo gaming: la gráfica vuelve a quedar libre al acabar la conversación
                        continue
                    if self.voz.hablando.is_set():
                        continue
                    if oido_nombre is not None:
                        oido_nombre.AcceptWaveform(data)
                    frase_audio.extend(data)
                    if len(frase_audio) > 16000 * 2 * 30:  # nunca más de 30 s
                        del frase_audio[: len(frase_audio) - 16000 * 2 * 30]
                    if not rec.AcceptWaveform(data):
                        parcial = json.loads(rec.PartialResult()).get("partial", "")
                        if parcial and parcial != getattr(self, "_ultimo_parcial", ""):
                            self._ultimo_parcial = parcial
                        continue
                    self._ultimo_parcial = ""
                    texto = norm(json.loads(rec.Result()).get("text", ""))
                    nombre_oido = ""
                    if oido_nombre is not None:
                        nombre_oido = norm(json.loads(oido_nombre.FinalResult()).get("text", ""))
                        oido_nombre.Reset()
                    audio_frase = bytes(frase_audio)
                    frase_audio.clear()
                    if not texto:
                        continue
                    ahora = time.time()
                    en_sesion = ahora < self.sesion_hasta or self.comandos.esperando_respuesta
                    nombre_detectado = any(re.search(rf"\b{re.escape(w)}\b", texto + " " + nombre_oido) for w in self.activas)
                    # Si está esperando confirmación ("sí"/"no") y Vosk oyó claramente la confirmación,
                    # evitar que Whisper la convierta en una alucinación ("Gracias").
                    if self.comandos.esperando_respuesta and texto in CONFIRMACIONES:
                        pass
                    elif (nombre_detectado or en_sesion) and (whisper.ok or getattr(whisper, "disponible", False)):
                        preciso = whisper(audio_frase)
                        if preciso == "":
                            continue  # ruido o silencio
                        if preciso:
                            texto_w = norm(preciso)
                            if not en_sesion and not any(re.search(rf"\b{re.escape(w)}\b", texto_w) for w in self.activas):
                                continue  # no iba conmigo: no se guarda nada
                            texto = texto_w
                            nombre_oido = ""
                    activa = next((w for w in self.activas if re.search(rf"\b{re.escape(w)}\b", texto)), None)
                    if not activa and any(re.search(rf"\b{re.escape(w)}\b", nombre_oido) for w in self.activas):
                        # el oído dedicado ha oído el nombre: quitar lo que el general entendió en su lugar
                        activa = "__nombre__"
                        texto = "__nombre__ " + re.sub(self.patron_confusiones, "", texto, count=1).strip()
                    if activa:
                        # Soporta "Wiko, pon el DJ" y también "Pon el DJ, Wiko, por favor"
                        antes, despues = (p.strip() for p in texto.split(activa, 1))
                        if len(antes) > len(despues) and despues in ("", "por favor", "porfa"):
                            orden = antes
                        else:
                            orden = f"{antes} {despues}".strip() if antes and despues else (despues or antes)
                    elif en_sesion:
                        orden = texto
                        if not self.comandos.esperando_respuesta and (len(orden) < 3 or (len(orden.split()) == 1 and orden in RUIDO)):
                            continue  # ruido suelto: ni respondo ni corto la conversación
                    else:
                        continue
                    if activa and orden in ("", "estas ahi", "estas", "oye", "hola"):
                        self.comandos.saludo()
                        self.sesion_hasta = time.time() + DURACION
                        self.estado_ui()
                    elif re.fullmatch(r"(vale |ok |muy bien |perfecto )?(gracias|muchas gracias|eso es todo|nada mas|ya esta|ya)( (jarvis|wiko|eso es todo|nada mas))?", orden):
                        if self.comandos.silencioso:
                            log("(ding grave) fin de la conversación")
                            ding(grave=True)
                        else:
                            self.voz.decir(random.choice([f"Para eso estoy, {self.comandos.t}.", f"Un placer, {self.comandos.t}.",
                                                          f"A su servicio. Llámeme si me necesita.", f"Siempre a mano, {self.comandos.t}."]))
                        self.sesion_hasta = 0
                        self.estado_ui()
                    else:
                        self._ejecutar(orden)
                        self.sesion_hasta = 0 if self.salir.is_set() else time.time() + DURACION
                        self.estado_ui()
                    # vaciar lo que se oyó mientras hablaba
                    rec.Reset()
                    frase_audio.clear()
                    while not self.q.empty():
                        self.q.get_nowait()

    def estado_ui(self):
        if self.ui is None:
            return
        if self.pausado.is_set():
            self.ui.estado("juego pausado" if getattr(self, "por_juego", False) else "pausado",
                           "En pausa por un juego" if getattr(self, "por_juego", False) else "En pausa (no escucho)")
        elif time.time() < self.sesion_hasta:
            self.ui.estado("escuchando", "Te escucho…")
        else:
            nombre = self.cfg.get("nombre", "Wiko")
            self.ui.estado("", f"Di «{nombre}» o pulsa 🎤")

    def _ejecutar(self, orden):
        if self.asistente is not None:
            return self.asistente.procesar(orden, "voz")
        if re.search(r"\b(descansa|apagate|desconectate)\b", orden):
            self.voz.decir(f"Como desee, {self.comandos.t}. Hasta luego.")
            self.salir.set()
            return
        if re.search(r"\b(silencio|callate|para)\b", orden) and len(orden.split()) <= 2:
            return self.voz.callar()
        try:
            self.comandos.ejecutar(orden)
        except Exception as e:
            log(f"error ejecutando '{orden}': {e}")
            self.voz.decir(f"Algo ha fallado, {self.comandos.t}.")


# ---------------------------------------------------------------- el asistente: une oído, cerebro, voz e interfaz


# ajustes de la ventana que se guardan tal cual en config.json (nombre -> tipo)
AJUSTES_SIMPLES = {"novedades_ubu": bool, "novedades_minutos": int, "avisos_ubu": bool, "voz_emocional": bool, "volumen_voz": int, "velocidad_voz": str, "animaciones": bool, "ahorro_bateria": bool,
                   "supervision_intervalo_s": int, "guardar_historial": bool, "sonidos": bool, "tema": str, "efectos": int,
                   "tamano": int, "opacidad": int, "posicion": str, "nivel_voz": str, "interrumpir_al_hablar": bool,
                   "respetar_llamadas": bool, "respetar_audio": bool, "iniciativa_nivel": int, "portapapeles_maximo": int,
                   "portapapeles_excluir": list}

JUEGOS_POR_DEFECTO = ["League of Legends.exe", "VALORANT-Win64-Shipping.exe", "GTA5.exe", "GTA5_Enhanced.exe", "PlayGTAV.exe",
                      "Minecraft.Windows.exe", "javaw.exe", "cs2.exe", "FortniteClient-Win64-Shipping.exe", "RocketLeague.exe",
                      "Overwatch.exe", "eldenring.exe", "FC25.exe", "FC26.exe", "Diablo IV.exe", "BlackOps6.exe", "cod.exe",
                      "RainbowSix.exe", "r5apex.exe", "Cyberpunk2077.exe", "witcher3.exe", "Palworld-Win64-Shipping.exe"]


class Asistente:
    def __init__(self, cfg):
        self.cfg = cfg
        from interfaz import UI

        self.ui = UI()
        self.voz = Voz(cfg)
        self.voz.ui = self.ui
        conv = Conversacion(cfg) if cfg.get("ollama", {}).get("activado") and not cfg.get("gemini_api_key") else None
        self.comandos = Comandos(cfg, decir_fn=self.voz.decir, ollama_fn=conv)
        self.comandos.extras.iniciar_planificador()
        self.comandos.voz = self.voz
        self.comandos.ui = self.ui
        try:
            from apps import Apps

            self.apps = Apps()
            log(f"{len(self.apps.indice)} programas encontrados")
        except Exception as e:
            log(f"no pude leer los programas: {e}")
            self.apps = None
        from cerebro import Cerebro

        self.cerebro = Cerebro(cfg, self.comandos, self.apps, self.comandos.decir, self.ui)
        self.voz.gemini = self.cerebro.g
        self.oido = Oido(cfg, self.voz, self.comandos)
        self.oido.asistente = self
        self.oido.ui = self.ui
        self.voz.oido = self.oido
        self.comandos.oido = self.oido
        self.saliendo = False
        self.lock = threading.Lock()
        self.parada = threading.Event()
        self.acciones = collections.deque(maxlen=60)
        self._iniciar_modulos()

    def _iniciar_modulos(self):
        """Gestor, monitor, notificaciones, modos, tareas, vigilancia e integraciones. Si uno falla, los demás siguen."""
        import funciones
        from funciones import guardar_config
        from modos import Modos
        from modulos import Gestor
        from notificaciones import Notificador

        funciones.CONFIG_VIVA = self.cfg
        cfg = self.cfg
        self.gestor = Gestor(cfg, guardar_config)
        self.cerebro.gestor = self.gestor
        self.cerebro.asistente = self
        self.notificador = Notificador(cfg, guardar_config)
        self.notificador.ui, self.notificador.sonar = self.ui, ding
        self.notificador.discrecion = self.comandos.discrecion
        self.modos = Modos(cfg, guardar_config)
        self.monitor = self.tareas = self.supervisor = self.seguridad = self.integraciones = None
        try:
            from modulos import Monitor

            self.monitor = Monitor()
            self.monitor.modo = lambda: self.modos.actual
        except Exception as e:
            log(f"monitor no disponible: {e}")
        self.bus = self.vigilante = self.portapapeles = self.buscador = self.habilidades = None
        self.automatizaciones = self.equipo = self.iniciativa = None
        try:
            from eventos import Bus, Vigilante

            self.bus = Bus()
            self.vigilante = Vigilante(self.bus)
        except Exception as e:
            log(f"eventos no disponibles: {e}")
        for mid, crear in (("tareas", self._crear_tareas), ("supervision", self._crear_vigilancia),
                           ("integraciones", self._crear_integraciones), ("portapapeles", self._crear_portapapeles),
                           ("buscador", self._crear_buscador), ("habilidades", self._crear_habilidades),
                           ("automatizaciones", self._crear_automatizaciones), ("agentes", self._crear_equipo),
                           ("iniciativa", self._crear_iniciativa)):
            try:
                crear()
            except Exception as e:
                self.gestor.error(mid, e)
                log(f"módulo {mid} no disponible: {e}")
        try:
            self.comandos.extras.plan.notificar = lambda tit, txt, cat: self.notificador.notificar(tit, txt, cat, "alta")
        except Exception:
            pass
        self.modos.al_cambiar.append(self.aplicar_modo)
        self.gestor.marcar("cerebro", "activo" if self.cerebro.g.listo else "sin clave")
        self.gestor.marcar("memoria", "activo")
        self.gestor.marcar("notificaciones", "activo")
        self.aplicar_modo(self.modos.actual, self.modos.ajustes())

    def _crear_tareas(self):
        from tareas import Motor

        self.tareas = Motor(self)
        self.gestor.marcar("tareas", "listo")

    def _crear_portapapeles(self):
        from funciones import guardar_config
        from portapapeles import Portapapeles

        self.portapapeles = Portapapeles(self.cfg, guardar_config)

    def _crear_buscador(self):
        from buscador import Buscador

        self.buscador = Buscador(self.cfg)

    def _crear_habilidades(self):
        from habilidades import Habilidades

        self.habilidades = Habilidades(self.cerebro)

    def _crear_automatizaciones(self):
        from automatizaciones import Planificador

        self.automatizaciones = Planificador(self)

    def _crear_equipo(self):
        from agentes import Equipo

        self.equipo = Equipo(self)

    def _crear_iniciativa(self):
        from iniciativa import Iniciativa

        self.iniciativa = Iniciativa(self)
        if self.bus:
            self.iniciativa.conectar(self.bus)
        if self.monitor:
            # Conserva cualquier consumidor previo del monitor y añade la iniciativa.
            callbacks = list(getattr(self.monitor, "al_medir", []))
            callback_iniciativa = self.iniciativa._proteger_evento("monitor", self.iniciativa.muestra)
            callbacks.append(callback_iniciativa)
            self.monitor.al_medir = callbacks
            self.monitor.al_top = self.iniciativa._proteger_evento("monitor_cpu", self.iniciativa.cpu_procesos)
            self.iniciativa.monitor_conectado = True

    def arrancar_segundo_plano(self):
        """Lo que funciona por eventos se pone en marcha aquí (todo duerme hasta que Windows avisa)."""
        g = self.gestor
        if self.portapapeles and g.activo("portapapeles"):
            self.portapapeles.iniciar()
            g.marcar("portapapeles", "escuchando")
        if self.vigilante:
            try:
                from sistema_win import carpetas_conocidas

                self.vigilante.vigilar(carpetas_conocidas()["descargas"])
            except Exception:
                pass
        if self.buscador and g.activo("buscador"):
            for c in self.buscador.carpetas():
                if self.vigilante:
                    self.vigilante.vigilar(c, recursivo=True)
            if self.bus:
                self._ult_reindex = 0

                def al_cambiar(_ev, carpeta=None, **_):
                    if time.time() - self._ult_reindex > 120 and not self.buscador.pausa.is_set():  # como mucho cada 2 min
                        self._ult_reindex = time.time()
                        threading.Thread(target=self.buscador.indexar, daemon=True).start()
                self.bus.suscribir("carpeta_cambiada", al_cambiar)
            threading.Timer(60, lambda: self.buscador.indexar() if not self.buscador.pausa.is_set() else None).start()
            g.marcar("buscador", "listo")
        if self.vigilante:
            self.vigilante.iniciar()
        if self.automatizaciones and g.activo("automatizaciones"):
            self.automatizaciones.iniciar()
            g.marcar("automatizaciones", "esperando")
        for mid in ("habilidades", "agentes", "iniciativa"):
            if getattr(self, {"agentes": "equipo"}.get(mid, mid), None):
                g.marcar(mid, "listo")
        if self.bus:
            self.bus.emitir("inicio")
            self.modos.al_cambiar.append(lambda modo, aj: self.bus.emitir("modo", modo=modo))

    def _crear_vigilancia(self):
        from vigilancia import Seguridad, Supervisor

        self.supervisor, self.seguridad = Supervisor(self), Seguridad(self)

    def _crear_integraciones(self):
        from integraciones import Integraciones

        self.integraciones = Integraciones(self.cfg, __import__("funciones").guardar_config,
                                           spotify=lambda: self.comandos.extras._sp())
        self.gestor.marcar("integraciones", "listo")

    def modulo_cambiado(self, mid, activo):
        """Encender o apagar un módulo en caliente: se libera lo que usaba."""
        if mid == "portapapeles" and self.portapapeles:
            self.portapapeles.iniciar() if activo else self.portapapeles.detener()
        elif mid == "automatizaciones" and self.automatizaciones:
            if activo and not (self.automatizaciones.hilo and self.automatizaciones.hilo.is_alive()):
                self.automatizaciones.parar = False
                self.automatizaciones.iniciar()
            elif not activo:
                self.automatizaciones.detener()
        elif mid == "buscador" and self.buscador:
            (self.buscador.pausa.clear if activo else self.buscador.pausa.set)()
        elif mid == "iniciativa" and self.iniciativa and activo:
            # Si se activa en caliente, no esperar al siguiente reinicio para revisar pendientes.
            threading.Thread(target=self.iniciativa.revision_diaria, daemon=True).start()
        self.gestor.marcar(mid, "activo" if activo else "desactivado")

    def aplicar_modo(self, modo, aj):
        """Aplica de verdad el modo: notificaciones, gráfica, vigilantes y panel."""
        self.notificador.modo_minimo = aj.get("notif_minima")
        self.oido.liberar_gpu = bool(aj.get("liberar_gpu"))
        w = getattr(self.oido, "whisper", None)
        if self.oido.liberar_gpu and w is not None and w.cargado and time.time() > self.oido.sesion_hasta:
            w.liberar()
        if self.supervisor:
            (self.supervisor.iniciar if self.gestor.activo("supervision") and aj.get("supervision") else self.supervisor.detener)()
        if self.seguridad:
            (self.seguridad.iniciar if aj.get("seguridad") or self.gestor.activo("seguridad") else self.seguridad.detener)()
        self._pausa_secundarios(modo == "gaming" or getattr(self.oido, "por_juego", False))
        self.ui.modo(modo, aj)
        log(f"modo {modo}" + (" (ahorro de batería)" if aj.get("ahorro") else ""))

    def registrar_accion(self, texto, ok=True):
        entrada = (datetime.now().strftime("%H:%M:%S"), texto[:120], bool(ok))
        self.acciones.append(entrada)
        log(f"acción: {texto[:160]}{'' if ok else ' (error)'}")
        self.ui.accion(*entrada)

    def parada_emergencia(self):
        """Para todo al instante: voz, control del ordenador, tareas autónomas, confirmaciones y vigilantes."""
        self.parada.set()
        self.cerebro.cancelado.set()
        self.voz.callar()
        self.parar_agente(silencioso=True)
        n = self.tareas.cancelar_todas() if self.tareas else 0
        self.comandos.extras.confirmar = None
        self.comandos.esperando_respuesta = False
        if self.supervisor:
            self.supervisor.detener()
        self.registrar_accion(f"PARADA DE EMERGENCIA ({n} tareas canceladas)")
        self.notificador.notificar("Parada de emergencia", "He detenido todo lo que estaba haciendo.", "seguridad", "urgente")
        self.ui.mensaje("sistema", "⛔ Parada de emergencia: voz, control del ordenador, tareas y supervisión detenidos.")
        self.parada.clear()

    # -------------------------------------------------- procesar una orden (voz o escrita)
    def vigilar_atascos(self):
        """Si una orden lleva más de 60 s sin terminar, apunta en el registro dónde está atascado cada hilo."""
        volcado = None
        inicio = time.time()
        avisos_arranque = [30, 120]
        while not self.oido.salir.is_set():
            time.sleep(10)
            etapa = getattr(self.oido, "etapa", "")
            if avisos_arranque and time.time() - inicio > avisos_arranque[0]:
                avisos_arranque.pop(0)
                if etapa != "Micrófono listo":
                    volcar_hilos(f"arranque atascado en: {etapa}")
            desde = getattr(self, "_procesando_desde", None)
            if desde and time.time() - desde > 60 and volcado != desde:
                volcado = desde
                volcar_hilos(f"orden atascada: {getattr(self, '_procesando', '')[:60]}")

    def procesar(self, texto, origen="voz"):
        texto = (texto or "").strip()
        if not texto:
            return
        self._procesando, self._procesando_desde = texto, time.time()
        try:
            return self._procesar(texto, origen)
        finally:
            self._procesando_desde = None

    def _procesar(self, texto, origen="voz"):
        self.ui.mensaje("usuario", texto)
        self.comandos.discrecion.orden_recibida()
        t = norm(texto)
        trato = self.cfg.get("tratamiento", "señor")
        # paradas inmediatas, sin pensar
        if re.fullmatch(r"(para|parar|stop|detente|alto|para ya|para wiko|cancela eso)", t):
            if self.parar_agente(silencioso=True):
                return
            return self.voz.callar()
        if re.fullmatch(r"(parada de emergencia|emergencia|para todo|paralo todo|detenlo todo|detente ya|stop todo)", t):
            return self.parada_emergencia()
        if re.fullmatch(r"(silencio|callate|calla)", t):
            return self.voz.callar()
        if re.fullmatch(r"(silencio total|modo silencio|no hables|deja de hablar|silencia tu voz)", t):
            self.voz.callar()
            self.voz.mudo = True
            self.ui.mensaje("sistema", "🔇 Voz silenciada: te respondo solo por escrito. Di «vuelve a hablar» para reactivarla.")
            return
        if re.fullmatch(r"(vuelve a hablar|puedes hablar|habla otra vez|activa tu voz|quita el silencio)", t):
            self.voz.mudo = False
            return self.voz.decir(f"De vuelta, {trato}.")
        if re.search(r"\b(descansa|apagate|desconectate|cierrate)\b", t) and len(t.split()) <= 4:
            self.voz.decir(f"Como desee, {trato}. Hasta luego.")
            return self.salir()
        with self.lock:
            self.ui.estado("pensando", "Pensando…")
            try:
                # un "sí/no" a una pregunta pendiente, o una orden aprendida: lo resuelve el intérprete local al instante
                if self.comandos.extras.confirmar is not None and re.match(
                        r"^(si|sí|no|vale|claro|adelante|hazlo|venga|confirmo|ok|de acuerdo|dejalo|mejor no|cancela)\b", t):
                    return self.comandos.ejecutar(texto)
                if self.comandos.extras.mem.buscar_aprendida(t):
                    return self.comandos.ejecutar(texto)
                rapida = orden_rapida(t)
                if rapida and self.cerebro.listo:  # órdenes de siempre: al instante y sin gastar cupo de la IA
                    t0 = time.time()
                    if rapida[0] == "hora":
                        ahora = datetime.now()
                        self.comandos.decir(f"Son las {ahora.hour}:{ahora.minute:02d}, {trato}.")
                    elif rapida[0] == "dia":
                        dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
                        meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                                 "noviembre", "diciembre"]
                        h = datetime.now()
                        self.comandos.decir(f"Hoy es {dias[h.weekday()]} {h.day} de {meses[h.month - 1]}, {trato}.")
                    else:
                        r = self.cerebro.ejecutar(*rapida)
                        if isinstance(r, dict) and r.get("error"):
                            self.comandos.decir(str(r.get("error")).capitalize() + ".")
                    log(f"orden rápida {rapida[0]} en {time.time() - t0:.2f}s")
                    return
                if self.cerebro.listo:
                    try:
                        if self.cerebro.procesar(texto):
                            return
                    except Exception as e:
                        log(f"cerebro no disponible ({str(e)[:200]}); uso el intérprete local")
                        if "429" in str(e):
                            self.ui.mensaje("sistema", "Cupo gratuito de Gemini agotado por ahora: uso el modo básico.")
                self.comandos.ejecutar(texto)
            except Exception as e:
                log(f"error procesando '{texto}': {e}")
                self.voz.decir(f"Algo ha fallado, {trato}.")
            finally:
                self.oido.estado_ui()

    # -------------------------------------------------- acciones de la ventana
    def escuchar_ya(self):
        if self.voz.hablando.is_set():
            self.voz.callar()  # el atajo también sirve para cortar a Wiko
        if self.oido.pausado.is_set():
            self.oido.pausado.clear()
            self.oido.por_juego = False
        self.oido.sesion_hasta = time.time() + self.oido.DURACION
        ding()
        self.oido.estado_ui()

    def alternar_pausa(self):
        if self.oido.pausado.is_set():
            self.oido.pausado.clear()
            self.oido.por_juego = False
        else:
            self.oido.pausado.set()
        self.oido.estado_ui()

    def parar_agente(self, silencioso=False):
        from pantalla import Agente

        if Agente.actual is not None:
            Agente.actual.detener()
            return True
        return False

    def guardar_clave_reserva(self, clave):
        """Segunda clave de Gemini (de otra cuenta de Google): se usa cuando la principal agota el cupo gratis."""
        clave = (clave or "").strip().strip('"').strip("'")
        if not re.match(r"^[A-Za-z0-9_.\-]{20,}$", clave):
            self.ui.mensaje("sistema", "Esa clave no parece válida.")
            return False
        try:
            import secretos

            nombre = "gemini_api_key_2" if not secretos.tiene("gemini_api_key_2") else "gemini_api_key_3"
            secretos.guardar(nombre, clave)
        except Exception as e:
            self.ui.mensaje("sistema", f"No he podido guardarla: {e}")
            return False
        if clave not in self.cerebro.g.reservas and clave != self.cerebro.g.clave:
            self.cerebro.g.reservas.append(clave)
        self.ui.mensaje("sistema", f"Clave de reserva guardada (cifrada). Tengo {len(self.cerebro.g.reservas)} de reserva.")
        return True

    def guardar_clave_gemini(self, clave):
        from funciones import guardar_config

        clave = clave.strip()
        clave = clave.strip().strip('"').strip("'")
        if not re.match(r"^[A-Za-z0-9_.\-]{20,}$", clave):
            self.ui.mensaje("sistema", "Esa clave no parece válida. Pulsa «Copiar clave» en Google AI Studio y pégala aquí.")
            return False
        self.cfg["gemini_api_key"] = clave
        try:
            import secretos

            secretos.guardar("gemini_api_key", clave)  # cifrada con DPAPI, fuera de config.json
            guardar_config({"gemini_api_key": ""})
        except Exception:
            guardar_config({"gemini_api_key": clave})
        self.cerebro.actualizar_clave(clave)
        self.voz.gemini = self.cerebro.g
        try:
            modelo = self.cerebro._modelo()
            self.ui.mensaje("sistema", f"Cerebro de Gemini activado ({modelo}). Ya puedes hablarme con naturalidad.")
        except Exception:
            self.ui.mensaje("sistema", "Clave guardada.")
        return True

    def abrir_especial(self, que):
        if que == "config":
            abrir(CONFIG_PATH)
        elif que == "registro":
            abrir(LOG_PATH)
        elif re.match(r"^https?://", que):
            import webbrowser

            webbrowser.open(que)

    def cambiar_ajuste(self, nombre, valor):
        from funciones import guardar_config

        if nombre == "respuestas_cortas":
            self.comandos.silencioso = bool(valor)
            guardar_config({"respuestas_cortas": bool(valor)})
        elif nombre == "voz_gemini":
            motor = "gemini" if valor else "edge"
            self.voz.motor = motor
            self.cfg["motor_voz"] = motor
            guardar_config({"motor_voz": motor})
            self.voz.decir(f"Así sueno ahora, {self.cfg.get('tratamiento', 'señor')}.")
        elif nombre == "pausa_juegos":
            self.cfg["pausa_juegos"] = bool(valor)
            guardar_config({"pausa_juegos": bool(valor)})
        elif nombre in AJUSTES_SIMPLES:
            tipo = AJUSTES_SIMPLES[nombre]
            valor = tipo(valor)
            self.cfg[nombre] = valor
            guardar_config({nombre: valor})
            if nombre in ("animaciones", "ahorro_bateria"):
                self.modos._avisar()
            elif nombre == "nivel_voz":
                self.comandos.silencioso = valor != "normal"
            elif nombre == "supervision_intervalo_s" and self.supervisor and self.supervisor.activo():
                self.supervisor.detener()
                self.aplicar_modo(self.modos.actual, self.modos.ajustes())
        elif nombre == "cerebro" and valor in ("auto", "gemini", "local"):
            self.cfg["cerebro"] = valor
            guardar_config({"cerebro": valor})
            if valor == "local" and not self.cerebro.local.listo:
                self.comandos.decir(f"No veo Ollama en marcha, {self.cfg.get('tratamiento', 'señor')}. Instálelo y descargue un modelo; mientras, sigo con Gemini.")
        elif nombre == "siempre_visible":
            self.cfg["siempre_visible"] = bool(valor)
            guardar_config({"siempre_visible": bool(valor)})
            try:
                self.ui.ventana.on_top = bool(valor)
            except Exception:
                pass

    def salir(self):
        self.saliendo = True
        self.oido.salir.set()
        try:
            if getattr(self, "icono", None):
                self.icono.stop()
        except Exception:
            pass
        try:
            if self.ui.ventana is not None:
                self.ui.ventana.destroy()
        except Exception:
            pass

    # -------------------------------------------------- vigilantes en segundo plano
    def vigilar_juegos(self):
        """Si abres un juego, deja de escuchar (y no gasta gráfica); al cerrarlo vuelve."""
        try:
            import psutil
        except ImportError:
            return
        juegos = {j.lower() for j in self.cfg.get("juegos", JUEGOS_POR_DEFECTO)}
        antes = None
        while not self.oido.salir.wait(8):
            try:
                nombres = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
            except Exception:
                continue
            # una sola consulta sirve para todo: avisa de programas abiertos y cerrados (automatizaciones, iniciativa)
            bus = getattr(self, "bus", None)
            if antes is not None and bus:
                for n in nombres - antes:
                    bus.emitir("app_abierta", nombre=n.replace(".exe", ""))
                for n in antes - nombres:
                    bus.emitir("app_cerrada", nombre=n.replace(".exe", ""))
            antes = nombres
            if not self.cfg.get("pausa_juegos", True) or not self.gestor.activo("pausa_juegos"):
                continue
            abierto = next((n for n in nombres if n in juegos), None)
            if abierto and not self.oido.pausado.is_set():
                self.oido.pausado.set()
                self.oido.por_juego = True
                log(f"modo juego: {abierto}")
                self.oido.estado_ui()
                self.ui.modo("gaming", {**self.modos.ajustes("gaming"), "auto": True})
                self._pausa_secundarios(True)
            elif not abierto and getattr(self.oido, "por_juego", False):
                self.oido.pausado.clear()
                self.oido.por_juego = False
                self.oido.estado_ui()
                self.ui.modo(self.modos.actual, self.modos.ajustes())
                self._pausa_secundarios(self.modos.actual == "gaming")

    def _pausa_secundarios(self, pausar):
        """Jugando: pausa la indexación y el vigilante de carpetas (y las automatizaciones no esenciales se omiten)."""
        b, v = getattr(self, "buscador", None), getattr(self, "vigilante", None)
        if b:
            (b.pausa.set if pausar else b.pausa.clear)()
        if v:
            (v.pausado.set if pausar else v.pausado.clear)()

    def vigilar_energia(self):
        """Con batería, perfil de bajo consumo (menos refresco, sin animaciones ni supervisión). Una mirada por minuto."""
        while not self.oido.salir.wait(60):
            b = self.monitor.bateria() if self.monitor else None
            if b is not None:
                if b["enchufado"] != getattr(self, "_enchufado", None) and getattr(self, "bus", None):
                    self.bus.emitir("bateria", enchufado=b["enchufado"])
                self._enchufado = b["enchufado"]
                self.modos.bateria(not b["enchufado"])

    def atajo_teclado(self):
        """Ctrl+Alt+W (configurable): hablar sin decir el nombre."""
        try:
            from pynput import keyboard
        except ImportError:
            return
        combo = self.cfg.get("atajo", "<ctrl>+<alt>+w")
        try:
            with keyboard.GlobalHotKeys({combo: self.escuchar_ya,
                                         self.cfg.get("atajo_parada", "<ctrl>+<alt>+q"): self.parada_emergencia}) as h:
                h.join()
        except Exception as e:
            log(f"atajo de teclado no disponible: {e}")


# ---------------------------------------------------------------- icono en la bandeja


def icono_imagen():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=(10, 20, 35, 255), outline=(0, 200, 255, 255), width=4)
    d.ellipse((22, 22, 42, 42), fill=(0, 200, 255, 255))
    return img


PID_PATH = BASE / "wiko.pid"


def volcar_hilos(motivo):
    """Escribe en el registro dónde está cada hilo (para saber qué se ha atascado)."""
    try:
        import faulthandler

        log(f"--- volcado de hilos ({motivo}) ---")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            faulthandler.dump_traceback(file=f, all_threads=True)
    except Exception:
        pass


def _atender_instancia(s, al_llamar, colgado=lambda: False):
    """El Wiko abierto contesta 'vivo' a otro que arranca (y enseña su ventana); si su ventana está colgada, no."""
    while True:
        try:
            con, _ = s.accept()
            if colgado():
                log("otro Wiko arranca y esta ventana está colgada: dejo que me sustituya")
                volcar_hilos("ventana colgada")
                con.close()
                continue
            con.sendall(b"vivo")
            con.close()
            threading.Thread(target=al_llamar, daemon=True).start()
        except Exception:
            time.sleep(1)


_RAPIDAS = [
    (r"(pausa|pausala|pon pausa|para la musica|pausa la musica|para la cancion|pausa spotify)", ("spotify", {"accion": "pausa"})),
    (r"(reanuda|reanudala|continua la musica|sigue la musica|quita la pausa|dale al play|play)", ("spotify", {"accion": "reanudar"})),
    (r"(siguiente|la siguiente|siguiente cancion|pasa la cancion|pasa de cancion|salta la cancion|otra cancion|cambia de cancion)",
     ("spotify", {"accion": "siguiente"})),
    (r"(anterior|la anterior|cancion anterior|pon la anterior|vuelve a la anterior)", ("spotify", {"accion": "anterior"})),
    (r"(que suena|que esta sonando|que cancion suena|como se llama esta cancion en spotify)", ("spotify", {"accion": "que_suena"})),
    (r"(sube (el )?volumen|sube el sonido|mas alto|subele)", ("sistema", {"accion": "subir_volumen"})),
    (r"(baja (el )?volumen|baja el sonido|mas bajo|bajale)", ("sistema", {"accion": "bajar_volumen"})),
    (r"(silencia( el ordenador| el sonido)?|quita el sonido|mutea)", ("sistema", {"accion": "silenciar"})),
    (r"(haz una captura|captura de pantalla|haz un pantallazo)", ("sistema", {"accion": "captura_pantalla"})),
    (r"(que hora es|dime la hora|que hora tenemos)", ("hora", {})),
    (r"(que dia es( hoy)?|a que estamos hoy|que fecha es( hoy)?)", ("dia", {})),
]


def orden_rapida(t):
    """('herramienta', args) si la frase es una orden de siempre que no necesita la IA; None si no."""
    t = re.sub(r"^(wiko|oye wiko|eh wiko)\s+", "", t.strip(" .,!?¿¡"))
    t = re.sub(r"\s+(por favor|porfa|wiko|ya)$", "", t).strip()
    m = re.fullmatch(r"(?:pon|sube|baja|deja)(?: el)? volumen (?:al|a|en) (\d{1,3})(?: por ciento)?", t)
    if m:
        return ("poner_volumen", {"nivel": min(100, int(m.group(1)))})
    for patron, accion in _RAPIDAS:
        if re.fullmatch(patron, t):
            return accion
    return None


def una_sola_instancia():
    """Impide abrir Wiko dos veces. Si el que hay abierto está colgado (no contesta), lo cierra y arranca este."""
    import socket

    for intento in range(2):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", 47321))
            s.listen(2)
            PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
            return s
        except OSError:
            s.close()
        if intento:
            return None
        try:  # ¿contesta el otro?
            c = socket.create_connection(("127.0.0.1", 47321), timeout=4)
            c.settimeout(4)
            vivo = c.recv(8) == b"vivo"
            c.close()
        except Exception:
            vivo = False
        if vivo:
            return None
        try:
            import psutil

            pid = int(PID_PATH.read_text(encoding="utf-8"))
            p = psutil.Process(pid)
            if "python" in p.name().lower():
                log(f"el Wiko anterior (pid {pid}) estaba colgado: lo cierro")
                p.kill()
                p.wait(5)
        except Exception as e:
            log(f"no pude cerrar el Wiko colgado: {e}")
        time.sleep(1)
    return None


def recortar_registro(max_bytes=1_500_000):
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > max_bytes:
            datos = LOG_PATH.read_bytes()[-max_bytes // 2:]
            LOG_PATH.write_bytes(datos[datos.find(b"\n") + 1:])
    except Exception:
        pass


_PRUEBA_WHISPER = r"""
import os, sys, site
from pathlib import Path
if sys.argv[1] == "gpu":
    for sp in site.getsitepackages():
        for sub in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
            d = Path(sp) / "nvidia" / sub / "bin"
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
import faster_whisper, ctranslate2
if sys.argv[1] == "gpu":
    n = ctranslate2.get_cuda_device_count()
    if n < 1:
        sys.exit(3)
    ctranslate2.get_supported_compute_types("cuda")
    if len(sys.argv) > 2 and sys.argv[2]:
        import numpy as np
        m = faster_whisper.WhisperModel(sys.argv[2], device="cuda", compute_type="int8_float16")
        list(m.transcribe(np.zeros(16000, dtype=np.float32), language="es")[0])
print("ok")
"""


def _probar(modo, limite, ruta=""):
    """Ejecuta la prueba en un proceso aparte: si se cuelga (gráfica bloqueada), se mata y Wiko sigue."""
    t0 = time.time()
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        exe = exe.parent / "python.exe"
    try:
        pr = subprocess.Popen([str(exe), "-c", _PRUEBA_WHISPER, modo, ruta or ""], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=0x08000000 if sys.platform == "win32" else 0)
    except Exception as e:
        log(f"prueba de Whisper ({modo}) no se pudo lanzar: {e}")
        return False
    try:
        pr.wait(timeout=limite)
    except subprocess.TimeoutExpired:
        try:
            pr.kill()
        except Exception:
            pass
        log(f"prueba de Whisper ({modo}) colgada tras {limite} s: no la uso")
        return False
    ok = pr.returncode == 0
    if not ok:
        try:
            err = (pr.stderr.read() or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
        except Exception:
            err = []
        log(f"prueba de Whisper ({modo}) falló (código {pr.returncode}) {err[0][:150] if err else ''}")
    else:
        log(f"prueba de Whisper ({modo}) bien en {time.time() - t0:.1f} s")
    return ok


def probar_whisper_aparte(cfg):
    """Decide (solo para esta sesión) si Whisper usa la gráfica, el procesador o nada, sin arriesgar a Wiko."""
    if not cfg.get("whisper", True):
        return
    ruta = ""
    try:
        if cfg.get("whisper_modelo", "auto") == "auto":
            ruta = Transcriptor._ruta_local(Transcriptor._carpeta_modelos(), "large-v3-turbo") or ""
    except Exception as e:
        log(f"no encuentro el modelo grande en disco ({e})")
    if cfg.get("whisper_gpu", True) and _probar("gpu", 90, ruta):
        return
    if cfg.get("whisper_gpu", True):
        log("la gráfica no responde bien: esta vez Whisper va en el procesador")
        cfg["whisper_gpu"] = False
    if not _probar("cpu", 40):
        log("Whisper no arranca ni en el procesador: esta vez solo escucho con Vosk")
        cfg["whisper"] = False


_WHISPER_PRECARGADO = None
VENTANA_LISTA = threading.Event()  # se activa cuando la ventana principal ya se ha enseñado


def precargar_whisper(cfg):
    """Carga Whisper grande en la gráfica con Wiko aún 'quieto' (sin ventana ni hilos): cargarlo en paralelo
    con todo lo demás lo dejaba colgado. Solo si la prueba aparte ha ido bien."""
    if not (cfg.get("whisper", True) and cfg.get("whisper_gpu", True)):
        return
    t0 = time.time()
    try:
        from faster_whisper import WhisperModel
        import numpy as np

        raiz = Transcriptor._carpeta_modelos()
        nombre_m = "large-v3-turbo" if cfg.get("whisper_modelo", "auto") == "auto" else cfg["whisper_modelo"]
        ruta = Transcriptor._ruta_local(raiz, nombre_m)
        if ruta:
            os.environ["HF_HUB_OFFLINE"] = "1"
        m = WhisperModel(ruta or nombre_m, device="cuda", compute_type="int8_float16", download_root=str(raiz))
        list(m.transcribe(np.zeros(16000, dtype=np.float32), language="es")[0])
        globals()["_WHISPER_PRECARGADO"] = (m, "cuda", nombre_m)
        log(f"Whisper '{nombre_m}' cargado en la gráfica al arrancar en {time.time() - t0:.1f} s")
    except Exception as e:
        log(f"no pude cargar Whisper en la gráfica al arrancar ({e}); lo intento luego en segundo plano")


def main():
    cfg = cargar_config()
    recortar_registro()

    if "--texto" in sys.argv:  # modo de prueba por teclado
        a = Asistente(cfg)
        print("Escribe órdenes (vacío para salir):")
        while True:
            o = input("> ").strip()
            if not o:
                break
            a.procesar(o, "escrito")
        return

    candado = una_sola_instancia()
    if candado is None:
        log("ya hay un Wiko abierto; este se cierra")
        return
    globals()["_candado"] = candado
    _instalar_registro_de_errores()
    t_arranque = time.time()

    # chivato a nivel de Windows: si en 25 s no se ha abierto el micrófono, apunta dónde está cada hilo
    # (funciona aunque todo Wiko esté congelado); se cancela solo al abrir el micrófono
    try:
        import faulthandler

        globals()["_chivato"] = open(LOG_PATH, "a", encoding="utf-8")
        faulthandler.dump_traceback_later(25, repeat=True, file=globals()["_chivato"])
    except Exception:
        pass
    probar_whisper_aparte(cfg)
    # Las librerías nativas (Whisper/CUDA, Vosk, audio) se cargan aquí, antes de abrir ventanas e hilos:
    # cargarlas a la vez que la ventana (WebView2) y el icono congelaba Wiko entero.
    for paso, cargar in (("CUDA", lambda: Transcriptor._preparar_cuda() if cfg.get("whisper", True) and cfg.get("whisper_gpu", True) else None),
                         ("Whisper", lambda: __import__("faster_whisper") if cfg.get("whisper", True) else None),
                         ("Vosk", lambda: __import__("vosk")),
                         ("audio", lambda: __import__("sounddevice"))):
        t_lib = time.time()
        try:
            cargar()
            log(f"librería {paso} lista en {time.time() - t_lib:.1f} s")
        except Exception as e:
            log(f"librería {paso} no disponible: {e}")
    # Whisper en la gráfica NO se carga aquí: con CUDA ya en marcha, la ventana principal (WebView2)
    # se congela al enseñarse ("Todo listo" para siempre). Se carga cuando la ventana ya está a la vista.
    a = Asistente(cfg)
    a.ventana_lista = VENTANA_LISTA
    if not cfg.get("pantalla_carga", True):
        threading.Timer(5, VENTANA_LISTA.set).start()
    log(f"arranque en {time.time() - t_arranque:.0f} s")
    threading.Thread(target=_atender_instancia, args=(candado, lambda: a.ui.mostrar(), getattr(a.ui, "colgada", lambda: False)), daemon=True).start()
    threading.Thread(target=a.vigilar_atascos, daemon=True).start()
    import avisos

    threading.Thread(target=avisos.bucle, args=(a,), daemon=True).start()
    import novedades

    threading.Thread(target=novedades.bucle, args=(a,), daemon=True).start()
    hilo = threading.Thread(target=a.oido.bucle, daemon=True)
    hilo.start()
    threading.Thread(target=a.vigilar_juegos, daemon=True).start()
    threading.Thread(target=a.atajo_teclado, daemon=True).start()
    a.arrancar_segundo_plano()
    if a.monitor:
        threading.Thread(target=a.monitor.bucle, args=(a.oido.salir,), daemon=True).start()
        threading.Thread(target=a.vigilar_energia, daemon=True).start()

    # icono junto al reloj
    try:
        import pystray

        def pausar(icon, item):
            a.alternar_pausa()

        a.icono = pystray.Icon(
            "Wiko", icono_imagen(), cfg.get("nombre", "Wiko"),
            menu=pystray.Menu(
                pystray.MenuItem("Mostrar ventana", lambda i, it: a.ui.mostrar(), default=True),
                pystray.MenuItem("Escuchando", pausar, checked=lambda item: not a.oido.pausado.is_set()),
                pystray.MenuItem("Modo gaming", lambda i, it: a.modos.cambiar("normal" if a.modos.actual == "gaming" else "gaming"),
                                 checked=lambda item: a.modos.actual == "gaming"),
                pystray.MenuItem("⛔ Parada de emergencia", lambda i, it: a.parada_emergencia()),
                pystray.MenuItem("Abrir configuración", lambda i, it: abrir(CONFIG_PATH)),
                pystray.MenuItem("Ver registro", lambda i, it: abrir(LOG_PATH)),
                pystray.MenuItem("Salir", lambda i, it: a.salir()),
            ),
        )
        a.icono.run_detached()
        a.notificador.icono = a.icono
    except Exception as e:
        log(f"sin icono en la bandeja: {e}")
        a.icono = None

    def vigilar():
        while not a.oido.salir.is_set() and hilo.is_alive():
            time.sleep(1)
        a.salir()

    threading.Thread(target=vigilar, daemon=True).start()

    if cfg.get("interfaz", True) and a.gestor.activo("panel"):
        try:
            from interfaz import lanzar

            lanzar(a)  # bloquea hasta salir
            a.oido.salir.set()
            return
        except Exception as e:
            log(f"no pude abrir la ventana ({e}); sigo solo con el icono")
    while not a.oido.salir.is_set():
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"fallo fatal: {e!r}")
        raise
