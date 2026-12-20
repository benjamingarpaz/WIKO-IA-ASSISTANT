# -*- coding: utf-8 -*-
"""Funciones extra de Jarvis/Wiko: estudio, recordatorios, sistema, tiempo, cálculo, Wikipedia, Spotify, impresión..."""
import ast
import json
import operator
import os
import random
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- números dichos con palabras -> cifras

_UNI = {
    "cero": 0, "uno": 1, "un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
    "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
    "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuno": 21,
    "veintiun": 21, "veintiuna": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25,
    "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29,
}
_DEC = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90}
_CEN = {"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500,
        "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900}


def _sin_tildes(t):
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")


def numeros_a_cifras(t):
    """'pon un temporizador de veinticinco minutos' -> 'pon un temporizador de 25 minutos'.
    'un'/'una' solo se convierten si van seguidos de una unidad de tiempo o de otra cifra."""
    toks = t.split()
    out, i = [], 0
    while i < len(toks):
        w = toks[i]
        if w in _UNI or w in _DEC or w in _CEN or w == "mil":
            if w in ("un", "una") and not (i + 1 < len(toks) and re.match(r"(minuto|hora|segundo|dia|mil)", toks[i + 1])):
                out.append(w)
                i += 1
                continue
            total = actual = 0
            prev_dec = False
            while i < len(toks):
                w = toks[i]
                if w in _CEN:
                    actual += _CEN[w]; prev_dec = False
                elif w in _DEC:
                    actual += _DEC[w]; prev_dec = True
                elif w in _UNI:
                    actual += _UNI[w]; prev_dec = False
                elif w == "mil":
                    total += (actual or 1) * 1000; actual = 0; prev_dec = False
                elif w == "y" and prev_dec and i + 1 < len(toks) and toks[i + 1] in _UNI and _UNI[toks[i + 1]] < 10:
                    prev_dec = False
                else:
                    break
                i += 1
            out.append(str(total + actual))
        else:
            out.append(w)
            i += 1
    return " ".join(out)


def duracion_segundos(t):
    """'25 minutos', '1 hora y media', 'media hora', '1 cuarto de hora', '90 segundos' -> segundos."""
    total = 0
    if re.search(r"\bmedia hora\b", t):
        total += 1800
    if re.search(r"\bcuarto de hora\b", t):
        total += 900
    for n, u in re.findall(r"(\d+(?:[.,]\d+)?) (hora|horas|minuto|minutos|segundo|segundos)\b", t):
        n = float(n.replace(",", "."))
        total += n * (3600 if u.startswith("hora") else 60 if u.startswith("minuto") else 1)
    if re.search(r"\bhoras? y media\b", t):
        total += 1800
    return int(total)


def hora_objetivo(t, ahora=None):
    """'a las 5 y media de la tarde', 'a las 17 30', 'mañana a las 8' -> datetime."""
    ahora = ahora or datetime.now()
    m = re.search(r"\ba las? (\d{1,2})(?: (?:y )?(\d{1,2}|media|cuarto)| menos (cuarto|\d{1,2}))?", t)
    if not m:
        return None
    h = int(m.group(1))
    mi = 0
    if m.group(2):
        mi = 30 if m.group(2) == "media" else 15 if m.group(2) == "cuarto" else int(m.group(2))
    if m.group(3):
        resta = 15 if m.group(3) == "cuarto" else int(m.group(3))
        h, mi = (h - 1) % 24, 60 - resta
    if re.search(r"de la (tarde|noche)", t) and h < 12:
        h += 12
    objetivo = ahora.replace(hour=h % 24, minute=mi % 60, second=0, microsecond=0)
    if re.search(r"\bmanana\b", t) and not re.search(r"de la manana", t):
        return objetivo + timedelta(days=1)
    if objetivo <= ahora and h < 12 and not re.search(r"de la manana", t) and objetivo + timedelta(hours=12) > ahora:
        objetivo += timedelta(hours=12)
    if objetivo <= ahora:
        objetivo += timedelta(days=1)
    return objetivo


def decir_duracion(seg):
    seg = int(round(seg))
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    partes = []
    if h:
        partes.append(f"{h} hora" + ("s" if h > 1 else ""))
    if m:
        partes.append(f"{m} minuto" + ("s" if m > 1 else ""))
    if s and not h:
        partes.append(f"{s} segundo" + ("s" if s > 1 else ""))
    return " y ".join(partes) or "nada"


# ---------------------------------------------------------------- calculadora segura

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _eval(nodo):
    if isinstance(nodo, ast.Expression):
        return _eval(nodo.body)
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, (int, float)):
        return nodo.value
    if isinstance(nodo, ast.BinOp) and type(nodo.op) in _OPS:
        a, b = _eval(nodo.left), _eval(nodo.right)
        if isinstance(nodo.op, ast.Pow) and abs(b) > 100:
            raise ValueError("demasiado grande")
        return _OPS[type(nodo.op)](a, b)
    if isinstance(nodo, ast.UnaryOp) and type(nodo.op) in _OPS:
        return _OPS[type(nodo.op)](_eval(nodo.operand))
    if isinstance(nodo, ast.Call) and getattr(nodo.func, "id", "") == "sqrt" and len(nodo.args) == 1:
        return _eval(nodo.args[0]) ** 0.5
    raise ValueError("expresión no permitida")


def calcular(t):
    e = t
    e = re.sub(r"\b(\d+) coma (\d+)\b", r"\1.\2", e)
    e = re.sub(r"\braiz cuadrada de (\d+(?:\.\d+)?)", r"sqrt(\1)", e)
    e = re.sub(r"\b(\d+(?:\.\d+)?) al cuadrado\b", r"(\1**2)", e)
    e = re.sub(r"\b(\d+(?:\.\d+)?) al cubo\b", r"(\1**3)", e)
    e = re.sub(r"\b(\d+(?:\.\d+)?) por ciento de (\d+(?:\.\d+)?)", r"(\1/100*\2)", e)
    reemplazos = [(r"\bmultiplicado por\b", "*"), (r"\bdividido (?:entre|por)\b", "/"), (r"\belevado a\b", "**"),
                  (r"\bmas\b", "+"), (r"\bmenos\b", "-"), (r"\bpor\b", "*"), (r"\bentre\b", "/"), (r"\bx\b", "*")]
    for a, b in reemplazos:
        e = re.sub(a, b, e)
    e = re.sub(r"\b(?!sqrt\b)[a-zñ]+\b", " ", e)
    e = re.sub(r"[^0-9+\-*/(). sqrt]", " ", e)
    e = re.sub(r"\s+", " ", e).strip()
    if not re.search(r"\d", e):
        return None
    try:
        r = _eval(ast.parse(e, mode="eval"))
    except Exception:
        return None
    if isinstance(r, float):
        r = round(r, 4)
        if r == int(r):
            r = int(r)
    return str(r).replace(".", ",")


# ---------------------------------------------------------------- tiempo (Open-Meteo, gratis y sin clave)

WMO = {0: "despejado", 1: "casi despejado", 2: "parcialmente nublado", 3: "nublado", 45: "con niebla", 48: "con niebla helada",
       51: "con llovizna débil", 53: "con llovizna", 55: "con llovizna intensa", 56: "con llovizna helada", 57: "con llovizna helada",
       61: "con lluvia débil", 63: "con lluvia", 65: "con lluvia fuerte", 66: "con lluvia helada", 67: "con lluvia helada",
       71: "con nevada débil", 73: "con nieve", 75: "con nevada fuerte", 77: "con granizo fino", 80: "con chubascos débiles",
       81: "con chubascos", 82: "con chubascos fuertes", 85: "con chubascos de nieve", 86: "con fuertes chubascos de nieve",
       95: "con tormenta", 96: "con tormenta y granizo", 99: "con tormenta fuerte y granizo"}


# ---------------------------------------------------------------- carpeta de capturas (la Imágenes real, también si está en OneDrive)


def carpeta_imagenes():
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

            # FOLDERID_Pictures {33E28130-4E1E-4676-835A-98395C3BC3BB}
            g = GUID(0x33E28130, 0x4E1E, 0x4676, (ctypes.c_ubyte * 8)(0x83, 0x5A, 0x98, 0x39, 0x5C, 0x3B, 0xC3, 0xBB))
            ruta = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(ruta)) == 0:
                p = Path(ruta.value)
                ctypes.windll.ole32.CoTaskMemFree(ruta)
                return p
        except Exception:
            pass
    for p in (Path.home() / "OneDrive" / "Imágenes", Path.home() / "OneDrive" / "Pictures", Path.home() / "Pictures"):
        if p.is_dir():
            return p
    return Path.home() / "Pictures"


def carpeta_capturas():
    carpeta = carpeta_imagenes() / "Capturas Wiko"
    carpeta.mkdir(parents=True, exist_ok=True)
    # traer las capturas antiguas que se guardaron fuera de OneDrive
    vieja = Path.home() / "Pictures" / "Capturas Jarvis"
    if vieja.is_dir() and vieja.resolve() != carpeta.resolve():
        import shutil

        for f in vieja.glob("*.png"):
            try:
                shutil.move(str(f), str(carpeta / f.name))
            except Exception:
                pass
        try:
            vieja.rmdir()
        except OSError:
            pass
    return carpeta


# ---------------------------------------------------------------- Windows: teclas multimedia, batería, bloqueo

def _tecla(vk, veces=1):
    if sys.platform != "win32":
        return
    import ctypes

    for _ in range(veces):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.02)


VK = {"vol_mas": 0xAF, "vol_menos": 0xAE, "mute": 0xAD, "play": 0xB3, "sig": 0xB0, "ant": 0xB1}


def bateria():
    if sys.platform != "win32":
        return None
    import ctypes

    class SPS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte), ("BatteryLifePercent", ctypes.c_byte),
                    ("SystemStatusFlag", ctypes.c_byte), ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

    s = SPS()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
    pct = s.BatteryLifePercent & 0xFF
    return (None if pct == 255 else pct), s.ACLineStatus == 1


CHISTES = [
    "¿Por qué el libro de matemáticas estaba triste? Porque tenía demasiados problemas.",
    "Un SELECT entra en un bar, ve dos tablas y pregunta: ¿puedo hacer un JOIN?",
    "Hay diez tipos de personas: las que entienden binario y las que no.",
    "¿Qué le dice un gen a otro? Nos vemos en la próxima generación.",
    "Mi relación con la estadística es significativa, señor, aunque con un p valor algo dudoso.",
    "¿Por qué la enzima fue a terapia? Porque tenía problemas de inhibición.",
    "Un programador va a comprar: compra una barra de pan y, si hay huevos, que traiga doce. Volvió con doce barras.",
    "¿Cuál es el colmo de un biólogo? Que su hijo sea un mutante y no lo quiera estudiar.",
]


# ---------------------------------------------------------------- planificador (temporizadores, recordatorios, modo estudio)


class Planificador:
    def __init__(self, decir, t):
        self.decir = decir
        self.t = t
        self.lock = threading.Lock()
        self.ruta = BASE / "recordatorios.json"
        self.items = []  # dicts: cuando (timestamp), texto, tipo
        self.estudio = None  # {"fase": "trabajo"/"descanso", "ciclo": n}
        self.despertar = threading.Event()
        self.notificar = None  # (titulo, texto, categoria) -> lo pone el asistente
        self._cargar()
        threading.Thread(target=self._bucle, daemon=True).start()

    def _cargar(self):
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
            ahora = time.time()
            self.items = [d for d in datos if d.get("tipo") == "recordatorio" and d["cuando"] > ahora - 3600]
        except Exception:
            self.items = []

    def _guardar(self):
        try:
            persist = [d for d in self.items if d.get("tipo") == "recordatorio"]
            self.ruta.write_text(json.dumps(persist, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    def añadir(self, segundos_o_dt, texto, tipo):
        cuando = segundos_o_dt.timestamp() if isinstance(segundos_o_dt, datetime) else time.time() + segundos_o_dt
        with self.lock:
            self.items.append({"cuando": cuando, "texto": texto, "tipo": tipo})
            self.items.sort(key=lambda d: d["cuando"])
            self._guardar()
        self.despertar.set()
        return cuando

    def cancelar(self, tipo=None):
        with self.lock:
            antes = len(self.items)
            self.items = [d for d in self.items if tipo and d["tipo"] != tipo]
            self._guardar()
            return antes - len(self.items)

    def lista(self, tipo="recordatorio"):
        with self.lock:
            return [dict(d) for d in self.items if d["tipo"] == tipo]

    def quitar(self, item):
        """Quita un recordatorio concreto (el dict que devolvió lista())."""
        with self.lock:
            for d in self.items:
                if d["tipo"] == item["tipo"] and d["texto"] == item["texto"] and abs(d["cuando"] - item["cuando"]) < 1:
                    self.items.remove(d)
                    self._guardar()
                    return True
        return False

    def proximo(self, tipo=None):
        with self.lock:
            for d in self.items:
                if tipo is None or d["tipo"] == tipo:
                    return d
        return None

    def empezar_estudio(self, minutos=25, descanso=5, ciclos=4):
        self.cancelar("estudio")
        self.estudio = {"trabajo": minutos, "descanso": descanso, "ciclos": ciclos, "ciclo": 1}
        self.añadir(minutos * 60, "fin_trabajo", "estudio")

    def _aviso_sonoro(self):
        if sys.platform == "win32":
            try:
                import winsound

                for f in (880, 1175, 1568):
                    winsound.Beep(f, 140)
            except Exception:
                pass

    def _bucle(self):
        while True:
            with self.lock:
                espera = (self.items[0]["cuando"] - time.time()) if self.items else 3600
            self.despertar.wait(max(0.2, min(espera, 3600)))
            self.despertar.clear()
            vencidos = []
            with self.lock:
                ahora = time.time()
                while self.items and self.items[0]["cuando"] <= ahora:
                    vencidos.append(self.items.pop(0))
            for d in vencidos:
                try:
                    if d["tipo"] == "recordatorio" and ahora - d["cuando"] > 120:  # p. ej. Wiko estaba cerrado a esa hora
                        h = datetime.fromtimestamp(d["cuando"])
                        d = {**d, "texto": f"se me pasó avisarle a las {h.hour}:{h.minute:02d}: {d['texto']}"}
                    self._disparar(d)
                except Exception:
                    pass
            if vencidos:
                with self.lock:
                    self._guardar()  # se borran del archivo solo después de avisar

    def _disparar(self, d):
        if self.notificar and d["tipo"] in ("temporizador", "recordatorio"):
            try:
                self.notificar("Temporizador" if d["tipo"] == "temporizador" else "Recordatorio", d["texto"], "recordatorios")
            except Exception:
                pass
        self._aviso_sonoro()
        if d["tipo"] == "temporizador":
            self.decir(f"{self.t.capitalize()}, el temporizador de {d['texto']} ha terminado.")
        elif d["tipo"] == "recordatorio":
            self.decir(f"{self.t.capitalize()}, le recuerdo: {d['texto']}.")
        elif d["tipo"] == "estudio" and self.estudio:
            e = self.estudio
            if d["texto"] == "fin_trabajo":
                if e["ciclo"] >= e["ciclos"]:
                    self.decir(f"Ha completado {e['ciclos']} bloques de estudio, {self.t}. Tómese un descanso largo de 20 minutos, se lo ha ganado.")
                    self.estudio = None
                    return
                self.decir(f"Bloque {e['ciclo']} terminado, {self.t}. Descanse {e['descanso']} minutos: levántese y beba agua.")
                self.añadir(e["descanso"] * 60, "fin_descanso", "estudio")
            else:
                e["ciclo"] += 1
                self.decir(f"Se acabó el descanso, {self.t}. Bloque {e['ciclo']} de {e['ciclos']}: {e['trabajo']} minutos de concentración.")
                self.añadir(e["trabajo"] * 60, "fin_trabajo", "estudio")


# ---------------------------------------------------------------- voces para probar ("cambia de voz")

VOCES = [
    ("es-ES-AlvaroNeural", "+0Hz", "+0%", "Álvaro"),
    ("es-ES-AlvaroNeural", "-6Hz", "-3%", "Álvaro, un poco más grave"),
    ("es-MX-JorgeNeural", "+0Hz", "+0%", "Jorge, de México"),
    ("es-ES-ElviraNeural", "+0Hz", "+0%", "Elvira"),
    ("es-ES-XimenaNeural", "+0Hz", "+0%", "Ximena"),
    ("es-MX-DaliaNeural", "+0Hz", "+0%", "Dalia, de México"),
]


CONFIG_VIVA = {}  # la config en memoria (la pone el asistente) para ajustes que se leen en caliente


def guardar_config(cambios):
    ruta = BASE / "config.json"
    try:
        cfg = json.loads(ruta.read_text(encoding="utf-8-sig"))
        cfg.update(cambios)
        ruta.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- memoria de uso: órdenes aprendidas, costumbres, deseos


def norm_simple(x):
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", str(x).lower()) if unicodedata.category(c) != "Mn")


class Memoria:
    TRIVIAL = re.compile(r"^(si|no|vale|gracias|repite|que hora es|que dia es.*|silencio|para|descansa|cuanto queda)$")

    def __init__(self):
        self.ruta_aprendido = BASE / "aprendido.json"
        self.ruta_historial = BASE / "historial.jsonl"
        self.ruta_deseos = BASE / "cosas_por_aprender.txt"
        try:
            self.aprendido = json.loads(self.ruta_aprendido.read_text(encoding="utf-8"))
        except Exception:
            self.aprendido = {}

    # órdenes enseñadas por el usuario
    def enseñar(self, frase, acciones):
        self.aprendido[frase] = acciones
        self.ruta_aprendido.write_text(json.dumps(self.aprendido, ensure_ascii=False, indent=1), encoding="utf-8")

    def olvidar(self, frase):
        for k in list(self.aprendido):
            if frase in k or k in frase:
                del self.aprendido[k]
                self.ruta_aprendido.write_text(json.dumps(self.aprendido, ensure_ascii=False, indent=1), encoding="utf-8")
                return k
        return None

    def buscar_aprendida(self, t):
        for frase, acciones in sorted(self.aprendido.items(), key=lambda x: -len(x[0])):
            if any(re.search(r"whatsapp|correo|email|mensaje|enviar|controlar|pulsar enter", norm_simple(x)) for x in acciones):
                continue  # atajos que envían mensajes: no se repiten a ciegas, la frase la entiende el cerebro (y pide confirmación)
            if re.search(rf"\b{re.escape(frase)}\b", t):
                return frase, acciones
        return None

    # historial para detectar costumbres
    def registrar(self, t):
        if self.TRIVIAL.match(t) or len(t) < 4 or not CONFIG_VIVA.get("guardar_historial", True):
            return
        try:
            with open(self.ruta_historial, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.time(), "t": t}, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def costumbre(self, ahora=None):
        """La orden que más repite a esta hora (±1 h) en los últimos 21 días, al menos 3 veces en 2 días distintos."""
        ahora = ahora or datetime.now()
        try:
            lineas = self.ruta_historial.read_text(encoding="utf-8").splitlines()[-3000:]
        except Exception:
            return None
        cuenta, dias = {}, {}
        limite = time.time() - 21 * 86400
        for l in lineas:
            try:
                d = json.loads(l)
            except Exception:
                continue
            if d["ts"] < limite:
                continue
            dt = datetime.fromtimestamp(d["ts"])
            dif = abs((dt.hour * 60 + dt.minute) - (ahora.hour * 60 + ahora.minute))
            if min(dif, 1440 - dif) > 60 or dt.date() == ahora.date():
                continue
            cuenta[d["t"]] = cuenta.get(d["t"], 0) + 1
            dias.setdefault(d["t"], set()).add(dt.date())
        mejores = [(n, t) for t, n in cuenta.items() if n >= 3 and len(dias[t]) >= 2]
        return max(mejores)[1] if mejores else None

    # cosas que aún no sabe hacer
    def apuntar_deseo(self, t):
        with open(self.ruta_deseos, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%d/%m/%Y %H:%M}  {t}\n")

    def deseos(self):
        try:
            return [l.split("  ", 1)[-1] for l in self.ruta_deseos.read_text(encoding="utf-8").splitlines() if l.strip()]
        except Exception:
            return []


VERBOS_ACCION = re.compile(
    r"^(abre|abreme|pon|ponme|haz|hazme|cambia|activa|desactiva|envia|enviame|manda|mandame|crea|creame|borra|"
    r"descarga|descargame|instala|reproduce|llama|conecta|enciende|graba|programa|configura|mueve|copia|guarda|"
    r"anade|agrega|organiza|ordena|limpia|comparte|sube|baja|lanza|ejecuta|reserva|compra|pide)\b")


# ---------------------------------------------------------------- el intérprete de las funciones extra


class Extras:
    def __init__(self, cmd):
        self.c = cmd  # instancia de Comandos (tiene decir, abrir, t, cfg, uni...)
        self.t = cmd.t
        self.plan = None
        self.confirmar = None  # función pendiente de un "sí"
        self.notas = BASE / "notas.txt"
        self.mem = Memoria()
        self.voz_idx = 0

    def iniciar_planificador(self):
        self.plan = Planificador(self.c.decir, self.t)

    def d(self, s):
        return self.c.decir(s)

    # -- confirmación por voz
    def pedir_confirmacion(self, pregunta, accion, al_rechazar=None):
        self.confirmar = accion
        self.confirmar_desde = time.time()  # una pregunta sin contestar caduca a los 90 s
        self.al_rechazar = al_rechazar  # la iniciativa aprende de los "no"
        self.c.esperando_respuesta = True
        self.d(pregunta)

    def responder_confirmacion(self, t):
        """True si era un sí o un no; False si ha dicho otra cosa (entonces se atiende como orden nueva)."""
        accion, self.confirmar = self.confirmar, None
        rechazo, self.al_rechazar = getattr(self, "al_rechazar", None), None
        if time.time() - getattr(self, "confirmar_desde", time.time()) > 90:
            return False  # la pregunta ya caducó: lo que diga es una orden nueva
        corta = len(t.split()) <= 5
        if re.search(r"^(si|sí|claro|vale|confirmo|adelante|hazlo|venga|por supuesto|si por favor|de acuerdo|ok)\b", t) and corta:
            accion()
            return True
        if re.search(r"^(no|nada|dejalo|cancela|mejor no|no gracias|para)\b", t) and corta:
            if rechazo:
                try:
                    rechazo()
                except Exception:
                    pass
            self.d(random.choice([f"Cancelado, {self.t}.", f"Entendido, lo dejamos, {self.t}.", f"Como prefiera, {self.t}."]))
            return True
        return False

    # -- la gran tabla de órdenes. Devuelve True si la ha atendido.
    def ejecutar(self, t):
        if self.confirmar and self.responder_confirmacion(t):
            return True
        self.confirmar = None
        n = numeros_a_cifras(t)

        # ---- órdenes que le ha enseñado el usuario
        m = re.search(r"\bcuando (?:te )?diga (.+?),? (?:tienes que |quiero que )?((?:abre|abreme|pon|ponme|activa|dime|lee|imprime|busca|modo|haz|di|sube|baja|cierra)\b.*)", t)
        if m:
            frase = m.group(1).strip()
            acciones = [a.strip() for a in re.split(r",? y (?=(?:abre|abreme|pon|ponme|activa|dime|lee|imprime|busca|modo|haz|di|sube|baja|cierra)\b)", m.group(2)) if a.strip()]
            self.mem.enseñar(frase, acciones)
            self.d(f"Aprendido, {self.t}. Cuando diga {frase}, haré esto: {', y luego '.join(acciones)}.")
            return True
        m = re.search(r"\b(?:olvida|borra) (?:la orden |lo de |el )?(.+)", t)
        if m and self.mem.aprendido:
            k = self.mem.olvidar(m.group(1).strip())
            if k:
                self.d(f"Olvidado: {k}, {self.t}.")
                return True
        if re.search(r"\bque (?:te he ensenado|ordenes te he ensenado|has aprendido)\b", t):
            if not self.mem.aprendido:
                self.d(f"Todavía no me ha enseñado nada, {self.t}. Pruebe: cuando diga modo clase, abre ubuvirtual y pon música.")
            else:
                self.d(f"Me ha enseñado {len(self.mem.aprendido)}: " + ". ".join(f"{k}: {', '.join(v)}" for k, v in self.mem.aprendido.items()) + ".")
            return True
        hallada = self.mem.buscar_aprendida(t)
        if hallada:
            frase, acciones = hallada
            for a in acciones:
                self.c.ejecutar(a)
            return True

        # ---- costumbres
        if re.search(r"\b(lo de siempre|lo de siempre por favor|lo habitual)\b", t):
            c = self.mem.costumbre()
            if c:
                self.c.ejecutar(c)
            else:
                self.d(f"Aún no conozco sus costumbres a esta hora, {self.t}.")
            return True

        # ---- lo que aún no sabe hacer
        if re.search(r"\b(que te falta por aprender|que no sabes hacer|que cosas te faltan|lista de cosas por aprender)\b", t):
            ds = self.mem.deseos()
            self.d(f"Tengo apuntadas {len(ds)} cosas por aprender, {self.t}: " + ". ".join(ds[-5:]) + ". Pídale a Claude que me las enseñe."
                   if ds else f"No tengo nada pendiente de aprender, {self.t}.")
            return True

        # ---- hablar más o menos
        if re.search(r"\b(habla mas|respondeme siempre|modo hablador|contestame siempre)\b", t):
            self.c.silencioso = False
            CONFIG_VIVA["nivel_voz"] = "normal"
            guardar_config({"respuestas_cortas": False, "nivel_voz": "normal"})
            self.d("Entendido. Le confirmaré todo en voz alta.")
            return True
        if re.search(r"\b(habla menos|modo silencioso|no hables tanto|solo lo importante|no me respondas siempre)\b", t):
            self.c.silencioso = True
            nivel = "silencioso" if "modo silencioso" in t else "discreto"
            CONFIG_VIVA["nivel_voz"] = nivel
            guardar_config({"respuestas_cortas": True, "nivel_voz": nivel})
            self.c.ultimo_dicho = None
            from jarvis import ding

            ding()
            return True

        # ---- voz
        if re.search(r"\b(cambia de voz|otra voz|cambiate la voz|siguiente voz|prueba otra voz)\b", t):
            voz = getattr(self.c, "voz", None)
            if voz:
                self.voz_idx = (self.voz_idx + 1) % len(VOCES)
                v, tono, vel, nombre = VOCES[self.voz_idx]
                voz.voz, voz.tono, voz.vel = v, tono, vel
                guardar_config({"voz": v, "tono": tono, "velocidad": vel})
                self.d(f"Hola, soy {nombre}. ¿Le gusta esta voz, {self.t}? Si no, dígame: cambia de voz.")
            return True

        # ayuda
        if re.search(r"\b(que puedes hacer|que sabes hacer|ayuda|tus funciones|que haces)\b", t):
            self.d(f"Puedo abrir e imprimir sus temas, apuntes y archivos del escritorio a doble cara, abrir aplicaciones y webs, decirle qué tiene pendiente y sus notas "
                   f"de UBUVirtual, el tiempo, poner temporizadores, recordatorios y el modo estudio, apuntar notas, hacer cuentas, "
                   f"buscar en Wikipedia, controlar el volumen y Spotify, hacer capturas, decirle la batería, bloquear o apagar "
                   f"el ordenador, contarle un chiste y conversar con usted, {self.t}.")
            return True

        # saludo con resumen del día
        if re.search(r"\b(buenos dias|buenas tardes)\b", t):
            ahora = datetime.now()
            saludo = "Buenos días" if ahora.hour < 14 else "Buenas tardes"
            self.d(f"{saludo}, {self.t}. Son las {ahora.hour} y {ahora.minute:02d}.")
            self.tiempo("")
            try:
                self.c.pendientes()
            except Exception:
                pass
            return True
        if re.search(r"\bbuenas noches\b", t):
            p = self.plan.proximo("recordatorio") if self.plan else None
            extra = f" Mañana le recordaré: {p['texto']}." if p else ""
            self.d(f"Buenas noches, {self.t}. Que descanse.{extra}")
            return True

        # repetir
        if re.search(r"\b(repite|repitelo|que has dicho|como dices)\b", t):
            self.d(getattr(self.c, "ultimo_dicho", None) or f"No he dicho nada aún, {self.t}.")
            return True

        # imprimir
        if re.search(r"\bimprim\w*|\bimpresora\b", t):
            return self.imprimir(n)

        # modo estudio / pomodoro
        if re.search(r"\b(modo estudio|modo concentracion|pomodoro|vamos a estudiar|a estudiar)\b", t):
            if re.search(r"\b(para|termina|quita|cancela|desactiva|sal del)\b", t):
                self.plan.cancelar("estudio"); self.plan.estudio = None
                self.d(f"Modo estudio desactivado, {self.t}.")
                return True
            m = re.search(r"(\d+) minutos", n)
            mins = int(m.group(1)) if m else 25
            self.plan.empezar_estudio(mins)
            self.d(f"Modo estudio activado, {self.t}. {mins} minutos de concentración, luego 5 de descanso, cuatro veces. Le aviso yo. Mucho ánimo.")
            return True

        # temporizador
        if re.search(r"\b(temporizador|cronometro|alarma en|avisame en|cuenta atras)\b", t) and not re.search(r"\b(cancela|quita|borra|para)\b", t):
            s = duracion_segundos(n)
            if not s:
                self.d(f"¿De cuánto tiempo lo quiere, {self.t}?")
                return True
            self.plan.añadir(s, decir_duracion(s), "temporizador")
            self.d(f"Temporizador de {decir_duracion(s)} en marcha, {self.t}.")
            return True
        if re.search(r"\b(cancela|quita|borra|para)\b.*\b(temporizador|temporizadores|recordatorio|recordatorios|alarma)\b", t):
            tipo = "recordatorio" if "recordatorio" in t else "temporizador"
            k = self.plan.cancelar(tipo)
            self.d(f"He cancelado {k} {tipo}{'es' if k != 1 and tipo == 'temporizador' else 's' if k != 1 else ''}, {self.t}." if k else f"No había ninguno, {self.t}.")
            return True
        if re.search(r"\b(cuanto queda|cuanto falta|que hora me queda)\b", t):
            p = self.plan.proximo()
            if not p:
                self.d(f"No hay nada en marcha, {self.t}.")
            else:
                que = {"estudio": "el bloque de estudio" if p["texto"] == "fin_trabajo" else "el descanso",
                       "temporizador": "el temporizador", "recordatorio": f"el recordatorio de {p['texto']}"}[p["tipo"]]
                self.d(f"Quedan {decir_duracion(p['cuando'] - time.time())} para {que}, {self.t}.")
            return True

        # recordatorios
        m = re.search(r"\b(recuerdame|recordarme|recordatorio)\b (?:que )?(.*)", n)
        if m:
            resto = m.group(2)
            cuando = None
            s = duracion_segundos(resto) if re.search(r"\ben \d|\bdentro de\b|media hora|cuarto de hora", resto) else 0
            if s:
                cuando = s
                texto = re.sub(r"\b(en|dentro de) .*?(horas?|minutos?|segundos?)( y media)?\b|\b(en )?media hora\b|\b(en )?1 cuarto de hora\b", "", resto)
            else:
                cuando = hora_objetivo(resto)
                texto = re.sub(r"\b(manana )?a las? \d+.*?(de la (manana|tarde|noche)|$)", "", resto)
            texto = re.sub(r"\s+", " ", texto).strip(" ,") or "lo que me pidió"
            if not cuando:
                self.d(f"¿Cuándo se lo recuerdo, {self.t}? Dígame, por ejemplo, en 20 minutos o a las 6.")
                return True
            ts = self.plan.añadir(cuando, texto, "recordatorio")
            dt = datetime.fromtimestamp(ts)
            dia = "mañana " if dt.date() > datetime.now().date() else ""
            self.d(f"De acuerdo, {self.t}. Le recordaré {texto} {dia}a las {dt.hour} y {dt.minute:02d}.")
            return True

        # notas rápidas
        m = re.search(r"\b(apunta|anota|toma nota de|toma nota|guarda la nota)\b (?:que )?(.+)", t)
        if m and not re.search(r"\bapuntes\b", t):
            with open(self.notas, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%d/%m/%Y %H:%M}  {m.group(2)}\n")
            self.d(f"Anotado, {self.t}.")
            return True
        if re.search(r"\b(lee|leeme|dime|repasa)\b.*\bnotas\b", t) and not re.search(r"\bubuvirtual|asignatura|examen\b", t):
            if not self.notas.exists():
                self.d(f"No tiene notas guardadas, {self.t}.")
                return True
            lineas = [l.split("  ", 1)[-1].strip() for l in self.notas.read_text(encoding="utf-8").splitlines() if l.strip()][-5:]
            self.d(f"Sus últimas notas, {self.t}: " + ". ".join(lineas) + ".")
            return True
        if re.search(r"\babre\w*\b.*\bmis notas\b", t):
            self.notas.touch(exist_ok=True)
            self.c.abrir(self.notas)
            self.d(f"Aquí tiene sus notas, {self.t}.")
            return True

        # notas de la uni (calificaciones)
        if re.search(r"\b(que nota|mis notas de|calificacion|calificaciones|como voy en|que he sacado)\b", t):
            self.calificaciones(t)
            return True

        # tiempo
        if re.search(r"\b(que tiempo|el tiempo|va a llover|llueve|temperatura|hace frio|hace calor|lloviendo)\b", t):
            self.tiempo(t)
            return True

        # calculadora
        if re.search(r"\b(cuanto es|cuanto son|calcula|calculame|raiz cuadrada)\b", t):
            r = calcular(n)
            self.d(f"Son {r}, {self.t}." if r is not None else f"No he sabido hacer esa cuenta, {self.t}.")
            return True

        # wikipedia
        m = re.search(r"\b(?:busca en wikipedia|wikipedia|quien es|quien fue|quien era)\b (.+)", t)
        if m:
            self.wikipedia(m.group(1))
            return True

        # música y volumen
        if re.search(r"\b(sube|subir|mas alto|aumenta)\b.*\bvolumen\b|\bsube el sonido\b", t):
            _tecla(VK["vol_mas"], 5); self.d(f"Hecho, {self.t}."); return True
        if re.search(r"\b(baja|bajar|mas bajo|reduce)\b.*\bvolumen\b|\bbaja el sonido\b", t):
            _tecla(VK["vol_menos"], 5); self.d(f"Hecho, {self.t}."); return True
        if re.search(r"\b(silencia|quita el sonido|mutea|pon en silencio)\b", t):
            _tecla(VK["mute"]); return True
        if self.spotify_orden(t):
            return True

        # archivos: renombrar / mover el último archivo (sin depender de Gemini)
        if self.archivo_por_voz(t, n):
            return True

        # sistema
        if re.search(r"\b(captura|pantallazo)\b", t):
            nombre = re.search(r"\b(?:llamal[ao]|ponle(?: de| el| como)? nombre|con (?:el )?nombre|guardal[ao] como|que se llame)\s+(?:de |como )?(.+?)(?:\s+(?:y|en)\s+(?:guardala |muevela |ponla )?(?:en |a |al )?(?:la carpeta |el |mi )?\S.*)?$", n)
            carpeta = re.search(r"\b(?:guardal[ao]|muevel[ao]|ponl[ao]|y)?\s*(?:en|al|a)\s+(?:la carpeta (?:de |del )?|el |mi |mis )?(escritorio|descargas|documentos|imagenes|.+? del escritorio|la carpeta .+)$", n)
            if nombre or (carpeta and re.search(r"\b(guardal[ao]|muevel[ao]|ponl[ao]|en la carpeta|en el escritorio|en descargas|en documentos)\b", n)):
                return self.captura(nombre.group(1).strip() if nombre else None,
                                    self._destino_voz(carpeta.group(1)) if carpeta else None)
            return self.captura()
        if re.search(r"\bbateria\b", t):
            b = bateria()
            if not b or b[0] is None:
                self.d(f"No puedo leer la batería, {self.t}.")
            else:
                self.d(f"Le queda un {b[0]} por ciento de batería, {self.t}" + (", y está enchufado." if b[1] else ", y no está enchufado."))
            return True
        if re.search(r"\bbloquea\b.*\b(ordenador|pantalla|pc|equipo)\b", t):
            if sys.platform == "win32":
                import ctypes

                ctypes.windll.user32.LockWorkStation()
            return True
        if re.search(r"\b(cancela|anula|para)\b.*\b(apagado|reinicio)\b", t):
            subprocess.run(["shutdown", "/a"], creationflags=0x08000000)
            self.d(f"Apagado cancelado, {self.t}.")
            return True
        if re.search(r"\b(apaga|reinicia|suspende)\b.*\b(ordenador|pc|equipo|portatil)\b", t):
            if "reinicia" in t:
                accion, texto, args = "reiniciar", "Reiniciando en 30 segundos", ["shutdown", "/r", "/t", "30"]
            elif "suspende" in t:
                accion, texto, args = "suspender", "Suspendiendo", ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
            else:
                accion, texto, args = "apagar", "Apagando en 30 segundos", ["shutdown", "/s", "/t", "30"]

            nombre_asist = self.c.cfg.get("nombre", "Jarvis")

            def hacer():
                self.d(f"{texto}, {self.t}. Si cambia de opinión, diga: {nombre_asist}, cancela el apagado.")
                subprocess.run(args, creationflags=0x08000000)

            self.pedir_confirmacion(f"¿Seguro que quiere {accion} el ordenador, {self.t}?", hacer)
            return True
        m = re.search(r"\bcierra\b (?:el |la )?(\w+(?: \w+)?)", t)
        if m:
            procesos = {"chrome": "chrome.exe", "navegador": "chrome.exe", "spotify": "Spotify.exe", "discord": "Discord.exe",
                        "steam": "steam.exe", "lol": "LeagueClient.exe", "league": "LeagueClient.exe", "word": "WINWORD.EXE",
                        "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE", "whatsapp": "WhatsApp.exe", "edge": "msedge.exe",
                        "visual studio": "Code.exe", "rstudio": "rstudio.exe", "obs": "obs64.exe"}
            nombre = next((k for k in procesos if re.search(rf"\b{k}\b", m.group(1))), None)
            if nombre:
                subprocess.run(["taskkill", "/IM", procesos[nombre]], creationflags=0x08000000, capture_output=True)
                self.d(f"Cerrando {nombre}, {self.t}.")
                return True

        # entretenimiento
        if re.search(r"\b(chiste|hazme reir|algo gracioso)\b", t):
            self.d(random.choice(CHISTES))
            return True
        if re.search(r"\b(gracias|muchas gracias)\b", t) and len(t.split()) <= 4:
            self.d(random.choice([f"Para eso estoy, {self.t}.", f"Un placer, {self.t}.", f"Siempre a su servicio, {self.t}."]))
            return True
        if re.search(r"\b(como estas|que tal estas)\b", t):
            self.d(f"Todos mis sistemas funcionan correctamente, {self.t}. ¿En qué le ayudo?")
            return True
        if re.search(r"\b(cara o cruz|lanza una moneda)\b", t):
            self.d(f"Ha salido {random.choice(['cara', 'cruz'])}, {self.t}.")
            return True
        m = re.search(r"\b(?:tira|lanza) (?:un )?dado\b", t)
        if m:
            self.d(f"Ha salido un {random.randint(1, 6)}, {self.t}.")
            return True
        return False

    # -------------------------------------------------- Spotify

    def _sp(self):
        if not hasattr(self, "_spotify"):
            from spotify import Spotify

            self._spotify = Spotify(self.c.cfg.get("spotify_client_id", ""))
        return self._spotify

    def spotify_orden(self, t):
        sp = self._sp()
        listo = sp.configurado and sp.conectado

        if re.search(r"\b(conecta\w*|vincula\w*|configura\w*|enlaza\w*)\b.*\bspotify\b", t):
            if not sp.configurado:
                self.d(f"Primero necesito el Client ID de su app de Spotify, {self.t}. Pídale a Claude que me lo configure.")
                return True
            self.d(f"Le abro Spotify en el navegador, {self.t}. Pulse Aceptar para darme permiso.")
            try:
                sp.conectar()
                self.d(f"Spotify conectado, {self.t}. Ya puede pedirme cualquier canción.")
            except Exception:
                self.d(f"No se ha completado la conexión con Spotify, {self.t}.")
            return True

        if re.search(r"\b(que cancion es esta|que suena|que esta sonando|como se llama esta cancion)\b", t):
            if listo:
                try:
                    s = sp.sonando()
                    self.d(f"Suena {s[0]}, de {s[1]}, {self.t}." if s else f"Ahora mismo no suena nada, {self.t}.")
                except Exception:
                    self.d(f"Spotify no me responde, {self.t}.")
                return True

        controles = [(r"\b(siguiente cancion|pasa la cancion|pasa de cancion|salta la cancion|siguiente)\b", "siguiente", "sig"),
                     (r"\b(cancion anterior|la anterior|vuelve a la anterior)\b", "anterior", "ant"),
                     (r"\b(pausa|para la musica|quita la musica|deten la musica)\b", "pausa", "play"),
                     (r"\b(reanuda|continua la musica|sigue con la musica|play)\b", "sigue", "play")]
        for patron, accion, tecla in controles:
            if re.search(patron, t) and not re.search(r"\b(estudio|temporizador|tema \w+ de)\b", t):
                if listo:
                    try:
                        sp.control(accion)
                        from jarvis import ding

                        ding()
                        return True
                    except Exception:
                        pass
                _tecla(VK[tecla])
                return True

        # Permite frases compuestas: "abre Spotify y pon el DJ", "ábreme el Spotify y ponme Bad Bunny"
        t_musica = re.sub(r"^(?:abre|abreme|abrir)\s+(?:el\s+)?spotify\s+y\s+", "", t).strip()
        m = re.match(r"^(?:pon|ponme|pon me|reproduce|reproduceme|quiero escuchar|toca|ponnos)\s+(.+)", t_musica)
        if not m and t_musica != t:
            m = re.match(r"^(?:abre|abreme|abrir)\s+(.+)", t_musica)
        if not m:
            return False

        pedido = m.group(1).strip()
        # Limpiar coletillas comunes para que "el dj de spotify por favor" llegue limpio
        pedido = re.sub(r"\b(?:por favor|porfa)\b", "", pedido)
        pedido = re.sub(r"\b(?:en|de)\s+spotify\b", "", pedido)
        pedido = re.sub(r"\s+", " ", pedido).strip()
        if not pedido:
            return False

        # no es música: temas de clase, temporizadores, volumen, apps, archivos...
        if re.search(r"\b(tema \w+|temporizador|alarma|volumen|apuntes|carpeta|modo|recordatorio|nota|escritorio|descargas|documentos)\b", pedido) \
                or self.c.asignatura(pedido)[0]:
            return False
        if any(re.search(rf"\b{re.escape(k)}\b", pedido) for k, _ in self.c.apps if k not in ("spotify", "musica")):
            return False

        from spotify import interpretar

        tipo, q = interpretar(pedido)
        if not listo:
            from urllib.parse import quote

            self.c.abrir("spotify:" if tipo in ("seguir", "dj") or not q else "spotify:search:" + quote(q))
            self.d(f"Le abro Spotify, {self.t}. Para que ponga las canciones y el DJ solo, dígame primero: conecta Spotify.")
            return True
        try:
            if tipo == "seguir":
                sp.reproducir(self.c.abrir)
                from jarvis import ding

                ding()
                return True
            elif tipo == "dj":
                ok = sp.poner_dj(self.c.abrir)
                self.d(f"Le pongo el DJ, {self.t}." if ok else f"Le he abierto el DJ en Spotify, {self.t}; dele al play si no arranca.")
                return True
            elif tipo == "playlist":
                elegida = sp.mi_playlist(q) or sp.playlist_publica(q)
                if not elegida:
                    self.d(f"No encuentro la lista {q}, {self.t}.")
                    return True
                sp.reproducir(self.c.abrir, contexto=elegida["uri"])
                self.d(f"Poniendo {elegida['name']}, {self.t}.")
                return True
            elif tipo == "album":
                a = (sp.buscar(q, "album", 1).get("albums", {}).get("items") or [None])[0]
                if not a:
                    self.d(f"No encuentro ese disco, {self.t}.")
                    return True
                sp.reproducir(self.c.abrir, contexto=a["uri"])
                self.d(f"Poniendo el disco {a['name']}, {self.t}.")
                return True
            elif tipo == "artist":
                a = sp.artista(q)
                if not a:
                    self.d(f"No encuentro a {q} en Spotify, {self.t}.")
                    return True
                sp.reproducir(self.c.abrir, contexto=a["uri"])
                self.d(f"Poniendo a {a['name']}, {self.t}.")
                return True
            else:  # canción, o "auto": si coincide con un artista lo pongo entero, si no la canción
                from jarvis import norm

                if tipo == "auto":
                    a = (sp.buscar(q, "artist", 1).get("artists", {}).get("items") or [None])[0]
                    if a and norm(a["name"]) == norm(q):
                        sp.reproducir(self.c.abrir, contexto=a["uri"])
                        self.d(f"Poniendo a {a['name']}, {self.t}.")
                        return True
                c = (sp.buscar(q, "track", 1).get("tracks", {}).get("items") or [None])[0]
                if not c:
                    self.d(f"No encuentro esa canción, {self.t}.")
                    return True
                sp.reproducir(self.c.abrir, uris=[c["uri"]])
                self.d(f"Poniendo {c['name']}, de {c['artists'][0]['name']}, {self.t}.")
            return True
        except Exception as e:
            try:
                from jarvis import log

                log(f"spotify error: {e}")
            except Exception:
                pass
            self.d(f"Spotify no me deja ahora, {self.t}." + (" ¿Tiene la app abierta?" if "aparece" in str(e) else ""))
            return True

    # -------------------------------------------------- implementaciones

    def imprimir(self, n):
        objetivo = None
        doble_cara = bool(re.search(r"\b(doble cara|dos caras|ambas caras)\b", n))
        en_carpeta_usuario = bool(re.search(r"\b(escritorio|descargas|documentos)\b", n))

        carpeta, alias = self.c.asignatura(n)
        from jarvis import numero_tema

        num = numero_tema(n)
        if en_carpeta_usuario:
            objetivo = self.c.buscar_libre(n)
            nombre = Path(objetivo).stem.replace("_", " ") if objetivo else ""
        elif carpeta and num:
            objetivo = self.c.buscar_tema(carpeta, num)
            nombre = f"el tema {num} de {alias}"
        elif carpeta and re.search(r"\b(apuntes|libro)\b", n):
            objetivo = self.c.buscar_apuntes(carpeta)
            nombre = f"los apuntes de {alias}"
        else:
            objetivo = self.c.buscar_libre(n, carpeta) or getattr(self.c, "ultimo_archivo", None)
            nombre = Path(objetivo).stem.replace("_", " ") if objetivo else ""

        if not objetivo:
            self.d(f"¿Qué quiere que imprima, {self.t}? No encuentro ese archivo.")
            return True
        if Path(objetivo).is_dir():
            self.d(f"De {alias} no hay unos apuntes en un solo archivo, {self.t}, sino los temas sueltos. Dígame qué tema imprimo.")
            return True

        def hacer():
            if sys.platform == "win32" and doble_cara:
                # Intenta activar impresión a doble cara en la impresora predeterminada de Windows
                ps = (
                    "$p = (Get-CimInstance Win32_Printer | Where-Object Default).Name; "
                    "if ($p) { Set-PrintConfiguration -PrinterName $p -DuplexingMode TwoSidedLongEdge -ErrorAction SilentlyContinue }"
                )
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)

            try:
                if sys.platform != "win32":
                    raise OSError("no es Windows")
                os.startfile(str(objetivo), "print")
                extra = " a doble cara" if doble_cara else ""
                self.d(f"Enviado a la impresora{extra}, {self.t}.")
            except Exception:
                # el visor de PDF (Edge, Chrome...) no admite imprimir directo: lo abro y abro el cuadro de imprimir
                self.c.abrir(objetivo)
                time.sleep(3.5)
                if sys.platform == "win32":
                    import ctypes

                    u = ctypes.windll.user32
                    u.keybd_event(0x11, 0, 0, 0); u.keybd_event(0x50, 0, 0, 0)
                    u.keybd_event(0x50, 0, 2, 0); u.keybd_event(0x11, 0, 2, 0)
                extra = " y marque doble cara" if doble_cara else ""
                self.d(f"Le he abierto el cuadro de imprimir, {self.t}. Solo tiene que pulsar Imprimir{extra}.")

        extra_preg = " a doble cara" if doble_cara else ""
        self.pedir_confirmacion(f"¿Imprimo {nombre}{extra_preg}, {self.t}?", hacer)
        return True

    def captura(self, nombre=None, carpeta=None):
        """Hace una captura. Con nombre y/o carpeta la guarda ya así (la carpeta se crea si no existe)."""
        try:
            from PIL import ImageGrab
            import sistema_win as sw

            destino = carpeta_capturas()
            if carpeta:
                destino = sw.resolver(carpeta, self.c.cfg.get("carpeta_uni"))
                if destino.suffix and not destino.is_dir():
                    destino = destino.parent
                destino.mkdir(parents=True, exist_ok=True)
            base = re.sub(r'[\\/:*?"<>|]', "-", str(nombre)).strip().rstrip(".") if nombre else ""
            base = re.sub(r"\.(png|jpg|jpeg)$", "", base, flags=re.I)
            ruta = sw._libre(destino / f"{base or f'captura_{datetime.now():%Y%m%d_%H%M%S}'}.png")
            ImageGrab.grab(all_screens=True).save(ruta)
            self.c.ultimo_archivo = str(ruta)
            ui = getattr(self.c, "ui", None)
            if ui is not None:
                ui.mensaje("sistema", f"Captura guardada en: {ruta}")
            if nombre or carpeta:
                self.d(f"Captura guardada como {ruta.stem}, en {sw.nombre_amigable(ruta.parent)}, {self.t}.")
            else:
                self.d(f"Captura guardada en Imágenes, carpeta Capturas Wiko, {self.t}.")
            return {"guardada": str(ruta)}
        except Exception as e:
            try:
                from jarvis import log

                log(f"captura falló: {e}")
            except Exception:
                pass
            self.d(f"No he podido hacer la captura, {self.t}.")
            return {"error": f"captura falló: {e}"}

    # -- archivos por voz sin IA: "renómbrala prueba 1", "muévela al escritorio", "deshazlo"
    _REF = r"(?:(?:la|lo|el|ese|esa|este|esta) (?:ultima |ultimo )?(?:captura|archivo|foto|imagen|documento|pdf)|la|lo|eso|esto)"

    def _destino_voz(self, txt):
        """'escritorio', 'la carpeta practicas del escritorio', 'bases de datos', 'descargas' → ruta para sistema_win."""
        x = re.sub(r"^(?:a |al |en |la carpeta (?:de |del )?|el |mi |mis )+", "", txt.strip()).strip(" .")
        m = re.match(r"(.+?) (?:del|de mi|en el|en mi) (escritorio|descargas|documentos|imagenes)$", x)
        if m:
            return f"{m.group(2)}/{m.group(1)}"
        if re.fullmatch(r"escritorio|descargas|documentos|imagenes|capturas|musica|videos", x):
            return x
        for codigo, alias in (self.c.cfg.get("asignaturas") or {}).items():
            nombres = [codigo.lower()] + [str(a).lower() for a in (alias if isinstance(alias, list) else [alias])]
            if any(_sin_tildes(a) == x or re.fullmatch(rf"(?:la carpeta de )?{re.escape(_sin_tildes(a))}", x) for a in nombres):
                return f"uni/{codigo}"
        return f"escritorio/{x}"

    def archivo_por_voz(self, t, n):
        import sistema_win as sw

        uni = self.c.cfg.get("carpeta_uni")
        ult = getattr(self.c, "ultimo_archivo", None)
        m_ren = re.search(r"\b(?:renombr\w*|cambia\w*(?: el)? nombre(?: de \w+)?|ponle(?: de| el| como)? nombre|llamal[ao]|que se llame)"
                          rf"\s+(?:{self._REF}\s+)?(?:a |como |por |en )?(.+)$", n)
        m_mov = re.search(rf"\b(?:mueve\w*|mover|llevate|llevala|llevalo)\s+(?:{self._REF}\s+)?(?:a|al|en|hacia)\s+(.+)$", n)
        deshacer = re.search(r"^(?:wiko )?(?:deshazlo|deshaz(?: eso| lo ultimo| el cambio)?|vuelve a dejarlo como estaba)$", n)
        if not (m_ren or m_mov or deshacer) or re.search(r"\b(captura|pantallazo)\b", n) and re.search(r"\bhaz\b", n):
            return False
        sw.fijar_contexto(ult, self.c.cfg.get("asignaturas") or {})
        ui = getattr(self.c, "ui", None)
        try:
            if deshacer:
                r = sw.deshacer_ultima()
                self.c.ultimo_archivo = r["vuelve_a"]
                self.d(f"Deshecho, {self.t}.")
                return True
            if not ult:
                self.d(f"¿Qué archivo, {self.t}? Ábralo o dígame su nombre.")
                return True
            if m_ren:
                nuevo = m_ren.group(1).strip(" .")
                r = sw.renombrar("ultimo", nuevo, uni)
                self.c.ultimo_archivo = r["renombrado"]
                if ui is not None:
                    ui.mensaje("sistema", f"✏️ {Path(r.get('desde', ult)).name} → {Path(r['renombrado']).name}")
                self.d(f"Ahora se llama {Path(r['renombrado']).stem}, {self.t}.")
            else:
                r = sw.mover("ultimo", self._destino_voz(m_mov.group(1)), uni)
                self.c.ultimo_archivo = r["movido"]
                if ui is not None:
                    ui.mensaje("sistema", f"📁 {Path(r['desde']).name} → {r['movido']}")
                self.d(f"Movido a {sw.nombre_amigable(Path(r['movido']).parent)}, {self.t}.".replace(" a el ", " al "))
        except Exception as e:
            self.d(f"No he podido, {self.t}: {e}.")
        return True

    def tiempo(self, t):
        import requests

        lugar = self.c.cfg.get("tiempo", {"lugar": "Burgos", "lat": 42.34, "lon": -3.70})
        try:
            r = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": lugar["lat"], "longitude": lugar["lon"], "timezone": "Europe/Madrid", "forecast_days": 2,
                        "current": "temperature_2m,weather_code",
                        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"},
                timeout=10,
            ).json()
        except Exception:
            return self.d(f"No consigo la previsión del tiempo, {self.t}.")
        if not isinstance(r, dict) or "daily" not in r:
            return self.d(f"El servicio del tiempo no responde ahora mismo, {self.t}.")
        dia = r["daily"]
        if re.search(r"\bmanana\b", t):
            i, cuando = 1, "Mañana"
            texto = f"{cuando} en {lugar['lugar']} estará {WMO.get(dia['weather_code'][i], 'variable')}"
        else:
            i, cuando = 0, "Ahora"
            texto = (f"Ahora en {lugar['lugar']} hace {round(r['current']['temperature_2m'])} grados y está "
                     f"{WMO.get(r['current']['weather_code'], 'variable')}")
        lluvia = dia["precipitation_probability_max"][i]
        texto += f", con máxima de {round(dia['temperature_2m_max'][i])} y mínima de {round(dia['temperature_2m_min'][i])}."
        if lluvia is not None and lluvia >= 40:
            texto += f" Hay un {lluvia} por ciento de probabilidad de lluvia: coja paraguas."
        if dia["temperature_2m_min"][i] <= 0:
            texto += " Habrá heladas, cuidado con la carretera."
        self.d(texto)

    def wikipedia(self, consulta):
        import requests

        h = {"User-Agent": "Jarvis-personal/1.0"}
        try:
            s = requests.get("https://es.wikipedia.org/w/api.php", headers=h, timeout=10,
                             params={"action": "query", "list": "search", "srsearch": consulta, "format": "json", "srlimit": 1}).json()
            hits = s["query"]["search"]
            if not hits:
                return self.d(f"No encuentro nada sobre {consulta} en Wikipedia, {self.t}.")
            titulo = hits[0]["title"]
            from urllib.parse import quote

            res = requests.get(f"https://es.wikipedia.org/api/rest_v1/page/summary/{quote(titulo)}", headers=h, timeout=10).json()
            extracto = res.get("extract", "")
            frases = re.split(r"(?<=[.!?])\s+", extracto)
            self.d(" ".join(frases[:2]) or f"No he podido leer el artículo, {self.t}.")
        except Exception:
            self.d(f"Wikipedia no responde, {self.t}.")

    def calificaciones(self, t):
        import requests

        tok_file = Path.home() / ".ubuvirtual-mcp" / "token.json"
        if not tok_file.exists():
            return self.d(f"No tengo acceso a UBUVirtual, {self.t}.")
        token = json.loads(tok_file.read_text(encoding="utf-8"))["token"]
        url = "https://ubuvirtual.ubu.es/webservice/rest/server.php"

        def ws(fn, **p):
            return requests.post(url, data={"wstoken": token, "wsfunction": fn, "moodlewsrestformat": "json", **p}, timeout=15).json()

        try:
            info = ws("core_webservice_get_site_info")
            if isinstance(info, dict) and info.get("exception"):
                return self.d(f"Mi acceso a UBUVirtual ha caducado, {self.t}.")
            cursos = ws("core_enrol_get_users_courses", userid=info["userid"])
            from jarvis import norm

            nt = norm(t)
            elegido = None
            for c in cursos:
                nombre = norm(re.sub(r"\(.*?\)", "", c["fullname"]))
                palabras = [w for w in nombre.split() if len(w) > 3]
                if palabras and any(w in nt for w in palabras):
                    elegido = c
                    break
            if not elegido:
                carpeta, alias = self.c.asignatura(nt)
                if alias:
                    elegido = next((c for c in cursos if norm(alias).split()[0] in norm(c["fullname"])), None)
            if not elegido:
                return self.d(f"¿De qué asignatura, {self.t}?")
            g = ws("gradereport_user_get_grade_items", courseid=elegido["id"], userid=info["userid"])
            items = [i for i in g["usergrades"][0]["gradeitems"] if i.get("gradeformatted") not in (None, "", "-") and i.get("itemname")]
            asig = re.sub(r"\s*\(.*?\)\s*", " ", elegido["fullname"]).strip().capitalize()
            if not items:
                return self.d(f"Aún no tiene notas publicadas en {asig}, {self.t}.")
            partes = [f"{i['itemname']}: {i['gradeformatted']}" for i in items[-5:]]
            self.d(f"Sus notas en {asig}, {self.t}. " + ". ".join(partes) + ".")
        except Exception:
            self.d(f"No he podido consultar sus notas, {self.t}.")
