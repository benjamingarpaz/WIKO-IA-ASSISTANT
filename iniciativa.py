# -*- coding: utf-8 -*-
"""Iniciativa de Wiko: detecta problemas, oportunidades y necesidades SIN comprobar nada en bucle.

Niveles (config "iniciativa_nivel"):
  0 pasivo    → nunca sugiere nada.
  1 discreto  → solo problemas importantes (RAM casi llena, un programa acaparando la CPU mucho rato).
  2 proactivo → además sugerencias útiles (descargas terminadas, tareas pendientes, entorno de trabajo, automatizar rutinas).
  3 avanzado  → además deja la acción preparada para que solo tengas que decir "sí".

Fuentes: eventos (descarga terminada, app abierta, inicio), las medidas que el monitor ya toma cada 30 s y, una vez al
día, el historial de órdenes. Aprende: si rechazas varias veces un tipo de sugerencia, deja de hacerla.
Nunca ejecuta nada sensible sin tu "sí"."""
import json
import re
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ARCHIVO = Path(__file__).resolve().parent / "iniciativa.json"
TIPOS = {
    "recursos": ("Recursos", 1), "descargas": ("Descargas terminadas", 2), "pendientes": ("Tareas pendientes", 2),
    "entorno": ("Preparar entorno de trabajo", 2), "rutinas": ("Automatizar rutinas", 2),
}
IDES = {"eclipse": "java", "idea64": "java", "intellij": "java", "code": None, "pycharm64": "python", "rstudio": "r", "netbeans": "java"}
DESTINOS = {".pdf": "documentos", ".docx": "documentos", ".doc": "documentos", ".pptx": "documentos", ".xlsx": "documentos",
            ".png": "imagenes", ".jpg": "imagenes", ".jpeg": "imagenes", ".webp": "imagenes", ".gif": "imagenes",
            ".zip": None, ".exe": None, ".msi": None}


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


class Iniciativa:
    def __init__(self, asistente):
        self.a = asistente
        self.datos = {"stats": {}, "ultimo_dia": "", "silenciados": []}
        try:
            self.datos.update(json.loads(ARCHIVO.read_text(encoding="utf-8")))
        except Exception:
            pass
        self.recientes = {}
        self.historial = []
        self.ram_alta = 0
        self.cpu_alta = Counter()
        self.lock = threading.Lock()
        self.eventos_recibidos = Counter()
        self.ultima_actividad = None
        self.ultimo_error = None
        self.bus_conectado = False
        self.monitor_conectado = False

    @property
    def nivel(self):
        if not self.a.gestor.activo("iniciativa"):
            return 0
        return max(0, min(3, int(self.a.cfg.get("iniciativa_nivel", 2))))

    def _guardar(self):
        ARCHIVO.write_text(json.dumps(self.datos, ensure_ascii=False, indent=1), encoding="utf-8")

    def _registrar_actividad(self, origen):
        self.eventos_recibidos[origen] += 1
        self.ultima_actividad = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _proteger_evento(self, origen, funcion):
        def ejecutar(*args, **kwargs):
            self._registrar_actividad(origen)
            try:
                return funcion(*args, **kwargs)
            except Exception as e:
                self.ultimo_error = f"{origen}: {e}"
                _log(f"iniciativa: error en evento {origen}: {e}")
                return None
        return ejecutar

    # ---------------------------------------------------------------- filtro común
    def _puede(self, tipo, clave, cada_s=3600):
        if self.nivel < TIPOS[tipo][1] or tipo in self.datos["silenciados"]:
            return False
        if getattr(self.a.modos, "actual", "") == "gaming" and tipo != "recursos":
            return False
        k = (tipo, clave)
        if time.time() - self.recientes.get(k, 0) < cada_s:
            return False  # no repetir
        self.recientes[k] = time.time()
        return True

    def _aprender(self, tipo, aceptada):
        s = self.datos["stats"].setdefault(tipo, {"aceptadas": 0, "rechazadas": 0})
        s["aceptadas" if aceptada else "rechazadas"] += 1
        if s["rechazadas"] >= 3 and s["rechazadas"] > 2 * s["aceptadas"] and tipo not in self.datos["silenciados"]:
            self.datos["silenciados"].append(tipo)
            _log(f"iniciativa: dejo de sugerir «{TIPOS[tipo][0]}» (rechazada a menudo)")
        self._guardar()

    def _anotar(self, tipo, texto):
        self.historial.append((datetime.now().strftime("%H:%M"), TIPOS[tipo][0], texto))
        self.historial = self.historial[-40:]
        ui = getattr(self.a, "ui", None)
        if ui is not None:
            ui.accion(datetime.now().strftime("%H:%M:%S"), f"💡 {texto[:100]}", True)

    def _avisar(self, tipo, titulo, texto, prioridad="normal"):
        self._anotar(tipo, texto)
        try:
            self.a.notificador.notificar(titulo, texto, "avisos", prioridad)
        except Exception as e:
            self.ultimo_error = f"notificaciones: {e}"
            _log(f"iniciativa: no se pudo mostrar el aviso: {e}")

    def _proponer(self, tipo, pregunta, accion):
        """Nivel 3: deja la acción preparada y pregunta. Nivel 2: solo sugiere."""
        self._anotar(tipo, pregunta)
        if self.nivel >= 3 and accion and self.a.comandos.extras.confirmar is None:
            def si():
                self._aprender(tipo, True)
                accion()

            self.a.comandos.extras.pedir_confirmacion(pregunta, si, al_rechazar=lambda: self._aprender(tipo, False))
        else:
            self.a.notificador.notificar("Sugerencia", pregunta.replace("¿", "").replace("?", "."), "avisos", "normal")

    # ---------------------------------------------------------------- fuentes
    def conectar(self, bus):
        bus.suscribir("descarga_terminada", self._proteger_evento("descarga_terminada", self.descarga))
        bus.suscribir("app_abierta", self._proteger_evento("app_abierta", self.app_abierta))
        bus.suscribir("inicio", self._proteger_evento(
            "inicio", lambda *_a, **_k: threading.Timer(90, self.revision_diaria).start()))
        self.bus_conectado = True

    def muestra(self, m):
        """La llama el monitor con cada medida (cada 30 s): no añade comprobaciones nuevas."""
        if self.nivel < 1:
            return
        if m.get("ram", 0) >= 90:
            self.ram_alta += 1
            if self.ram_alta >= 2 and self._puede("recursos", "ram", 1800):
                top = self._top_ram()
                self._avisar("recursos", "Memoria casi llena", f"La RAM está al {m['ram']} %." + (f" Lo que más usa: {top}." if top else ""), "alta")
        else:
            self.ram_alta = 0

    def cpu_procesos(self, top):
        """Programas acaparando la CPU (lista del monitor, solo cuando ya se ha calculado)."""
        if self.nivel < 1:
            return
        vistos = set()
        for p in top:
            if p["cpu"] >= 40:
                vistos.add(p["nombre"])
                self.cpu_alta[p["nombre"]] += 1
                if self.cpu_alta[p["nombre"]] >= 4 and self._puede("recursos", "cpu:" + p["nombre"], 3600):
                    nombre = p["nombre"]
                    texto = f"{nombre} lleva un rato usando mucha CPU ({p['cpu']:.0f} %)."
                    if self.nivel >= 3:
                        self._proponer("recursos", f"{texto} ¿Lo cierro?", lambda: self.a.cerebro.ejecutar(
                            "procesos", {"accion": "forzar_cierre", "nombre": nombre}))
                    else:
                        self._avisar("recursos", "Consumo alto", texto)
        for n in list(self.cpu_alta):
            if n not in vistos:
                del self.cpu_alta[n]

    @staticmethod
    def _top_ram():
        try:
            from sistema_win import procesos

            p = procesos("memoria", 1)["procesos"][0]
            return f"{p['nombre']} ({p['ram_mb'] / 1024:.1f} GB)"
        except Exception:
            return ""

    def descarga(self, _evento, ruta, **_):
        p = Path(ruta)
        au = getattr(self.a, "automatizaciones", None)
        if au and any(x["estado"] == "activa" and x["disparador"].get("tipo") == "descarga_terminada" for x in au.items):
            return  # ya hay una automatización que se ocupa de las descargas
        if not self._puede("descargas", p.name, 10**9):
            return
        destino = self._destino(p)
        if destino and self.nivel >= 3:
            self._proponer("descargas", f"Ha terminado de descargarse {p.name}. ¿Lo muevo a {destino}?",
                           lambda: self._mover(p, destino))
        else:
            self._anotar("descargas", f"Descarga terminada: {p.name}")
            self.a.notificador.notificar("Descarga terminada", p.name + (f" · Sugerencia: moverlo a {destino}" if destino else ""), "avisos")

    def _destino(self, p):
        import unicodedata

        def nn(t):
            return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")

        n = nn(re.sub(r"([a-z])([A-Z])", r"\1 \2", p.stem)).replace("_", " ").replace("-", " ")
        compacto = n.replace(" ", "")
        for _carpeta, alias in self.a.cfg.get("asignaturas", {}).items():  # apuntes de una asignatura → su carpeta de la uni
            for x in alias:
                x = nn(x)
                if re.search(rf"\b{re.escape(x)}\b", n) or (len(x) > 5 and x.replace(" ", "") in compacto):
                    return f"uni/{_carpeta}"
        return DESTINOS.get(p.suffix.lower())

    def _mover(self, p, destino):
        try:
            from sistema_win import mover

            r = mover(str(p), destino, self.a.cfg.get("carpeta_uni"))
            self.a.comandos.decir(f"Movido a {destino}.")
            self.a.registrar_accion(f"iniciativa: {p.name} → {destino}")
            return r
        except Exception as e:
            self.a.comandos.decir(f"No he podido moverlo: {e}.")

    def app_abierta(self, _evento, nombre, **_):
        n = nombre.lower()
        lenguaje = next((v for k, v in IDES.items() if n == k or n.startswith(k)), "?")
        if lenguaje == "?":
            return
        b = getattr(self.a, "buscador", None)
        proyectos = b.proyectos(lenguaje) if b else []
        # No consumir el periodo de espera si todavía no hay proyectos indexados.
        if not proyectos or not self._puede("entorno", n, 4 * 3600):
            return
        pr = proyectos[0]
        texto = f"Has abierto {nombre}. Tu proyecto más reciente es {pr['proyecto']}."
        if self.nivel >= 3:
            self._proponer("entorno", texto + " ¿Abro su carpeta?", lambda: self.a.comandos.abrir(pr["ruta"]))
        else:
            self._avisar("entorno", "Entorno de trabajo", texto)

    def revision_diaria(self):
        """Una vez al día (poco después de arrancar): tareas pendientes y rutinas que se podrían automatizar."""
        hoy = datetime.now().strftime("%Y-%m-%d")
        if self.datos.get("ultimo_dia") == hoy or self.nivel < 2:
            return
        self.datos["ultimo_dia"] = hoy
        self._guardar()
        try:
            pend = [r["texto"] for r in self.a.cerebro.recuerdos.items if r["categoria"] == "tarea" and not r.get("hecho")]
            if pend and self._puede("pendientes", hoy, 86400):
                self._avisar("pendientes", "Pendiente", f"Tienes {len(pend)} tarea(s): " + "; ".join(pend[:3]))
        except Exception:
            pass
        rutina = self._rutina()
        if rutina and self._puede("rutinas", rutina[0], 7 * 86400):
            orden, hora = rutina
            texto = f"Sueles pedirme «{orden}» sobre las {hora}:00. ¿Lo automatizo cada día?"
            if self.nivel >= 3:
                self._proponer("rutinas", texto, lambda: self.a.automatizaciones.crear(
                    f"Rutina: {orden[:40]}", {"tipo": "hora", "valor": f"{hora:02d}:00"}, {"tipo": "orden", "valor": orden},
                    "Creada por sugerencia de Wiko"))
            else:
                self._avisar("rutinas", "Idea", texto.replace("¿Lo automatizo cada día?", "Puedo automatizarlo si quieres."))

    @staticmethod
    def _rutina():
        """La misma orden, a la misma hora, en 3 días distintos o más (de las últimas 600)."""
        ruta = Path(__file__).resolve().parent / "historial.jsonl"
        if not ruta.exists():
            return None
        vistos = {}
        for linea in ruta.read_text(encoding="utf-8", errors="ignore").splitlines()[-600:]:
            try:
                e = json.loads(linea)
            except Exception:
                continue
            t = re.sub(r"\s+", " ", str(e.get("t", "")).lower()).strip()
            if len(t) < 6:
                continue
            d = datetime.fromtimestamp(e.get("ts", 0))
            vistos.setdefault((t, d.hour), set()).add(d.date())
        mejores = sorted(((len(dias), k) for k, dias in vistos.items() if len(dias) >= 3), reverse=True)
        return mejores[0][1] if mejores else None

    def estado(self):
        nivel_configurado = max(0, min(3, int(self.a.cfg.get("iniciativa_nivel", 2))))
        activo = self.a.gestor.activo("iniciativa")
        motivo = None
        if not activo:
            motivo = "El módulo Iniciativa está desactivado en el gestor de módulos."
        elif nivel_configurado == 0:
            motivo = "Nivel 0: iniciativa desactivada."
        elif nivel_configurado == 1:
            motivo = "Nivel 1: solo avisa de RAM/CPU altas; las sugerencias requieren nivel 2."
        elif not self.bus_conectado:
            motivo = "El bus de eventos no está conectado; no detectará descargas ni aplicaciones."
        elif not self.monitor_conectado:
            motivo = "El monitor del sistema no está conectado."
        return {"activo": activo, "nivel": self.nivel, "nivel_configurado": nivel_configurado,
                "motivo_si_no_actua": motivo, "bus_conectado": self.bus_conectado,
                "monitor_conectado": self.monitor_conectado,
                "monitor_recibiendo": self.eventos_recibidos.get("monitor", 0) > 0,
                "eventos_recibidos": dict(self.eventos_recibidos),
                "ultima_actividad": self.ultima_actividad, "ultimo_error": self.ultimo_error,
                "silenciados": [TIPOS[t][0] for t in self.datos["silenciados"] if t in TIPOS],
                "aprendizaje": {TIPOS[k][0]: v for k, v in self.datos["stats"].items() if k in TIPOS},
                "historial": self.historial[-15:]}

    def reiniciar_aprendizaje(self):
        self.datos["stats"], self.datos["silenciados"] = {}, []
        self._guardar()
