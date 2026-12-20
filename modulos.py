# -*- coding: utf-8 -*-
"""Gestor central de módulos de Wiko y monitor de consumo.

Cada módulo tiene: estado, interruptor ON/OFF (config["modulos"]), dependencias, permisos, consumo medido
o aproximado y registro de errores. Si un módulo falla, se anota aquí y el resto sigue funcionando."""
import collections
import importlib.util
import os
import subprocess
import sys
import threading
import time

# id: (nombre visible, descripción, dependencias pip, permisos, activo por defecto, consumo aproximado si no se mide)
MODULOS = {
    "escucha":       ("Escucha", "Micrófono y palabra de activación (Vosk)", ["sounddevice", "vosk"], ["micrófono"], True, "≈60 MB RAM"),
    "whisper":       ("Reconocimiento preciso", "Whisper en la gráfica o la CPU", ["faster_whisper"], ["micrófono", "gráfica"], True, "≈1,5 GB VRAM"),
    "voz":           ("Voz", "Síntesis de voz (Edge / Gemini)", ["edge_tts", "pygame"], ["internet", "altavoces"], True, "≈20 MB RAM"),
    "cerebro":       ("Cerebro Gemini", "Entiende lenguaje natural y decide acciones", ["requests"], ["internet"], True, "en la nube"),
    "cerebro_local": ("Cerebro local", "Modelos de Ollama sin internet (solo bajo demanda)", ["requests"], ["CPU/gráfica"], True, "lo que use Ollama"),
    "control":       ("Control de Windows", "Ventanas, procesos, teclas, archivos y volumen", ["psutil", "pyautogui"], ["teclado", "ratón", "archivos"], True, "<5 MB"),
    "vision":        ("Visión de pantalla", "Mirar la pantalla y hacer tareas con el ratón (bajo demanda)", ["pyautogui", "PIL"], ["pantalla"], True, "solo al usarla"),
    "supervision":   ("Supervisión de pantalla", "Revisa la pantalla cada cierto tiempo y avisa de errores", ["PIL"], ["pantalla", "internet"], False, "una captura pequeña por intervalo"),
    "tareas":        ("Tareas autónomas", "Planifica y ejecuta tareas de varios pasos", ["requests"], ["internet"], True, "solo mientras trabaja"),
    "memoria":       ("Memoria", "Recuerdos y conversaciones pasadas", [], ["archivos de Wiko"], True, "<2 MB"),
    "comunicacion":  ("WhatsApp y correo", "Redacta y envía tras confirmar", ["pyautogui"], ["teclado", "contactos"], True, "<2 MB"),
    "spotify":       ("Spotify", "Música, Me gusta y playlists", ["requests"], ["cuenta de Spotify"], True, "<2 MB"),
    "integraciones": ("Integraciones", "GitHub, Home Assistant, Discord…", ["requests"], ["cuentas conectadas"], True, "<2 MB"),
    "notificaciones": ("Notificaciones", "Avisos de Windows y de la ventana", [], ["notificaciones"], True, "<1 MB"),
    "panel":         ("Panel holográfico", "La ventana de Wiko", ["webview"], ["pantalla"], True, "≈80-150 MB (WebView2)"),
    "pausa_juegos":  ("Pausa al jugar", "Libera micro y gráfica si abres un juego", ["psutil"], ["lista de procesos"], True, "una consulta cada 8 s"),
    "agentes":       ("Equipo de agentes", "Programador, investigador, analista, técnico y asistente (solo mientras trabajan)", ["requests"], ["internet"], True, "solo mientras trabajan"),
    "iniciativa":    ("Iniciativa", "Avisos y sugerencias por eventos (niveles 0-3)", [], ["notificaciones"], True, "sin comprobaciones propias"),
    "portapapeles":  ("Portapapeles inteligente", "Historial de lo que copias (por eventos de Windows)", [], ["portapapeles"], True, "<2 MB, 0 % CPU en reposo"),
    "buscador":      ("Buscador universal", "Índice de tus carpetas por nombre y contenido", ["pypdf"], ["archivos"], True, "índice en disco; lee solo lo que cambia"),
    "habilidades":   ("Habilidades", "Tareas que le enseñas, hechas con sus herramientas", [], ["las de cada habilidad"], True, "<1 MB"),
    "automatizaciones": ("Automatizaciones", "Un solo planificador por horas y eventos", [], ["las de cada acción"], True, "un hilo dormido"),
    "seguridad":     ("Vigilancia de seguridad", "Procesos y conexiones sospechosas (modo seguridad)", ["psutil"], ["procesos", "red"], False, "una revisión por minuto"),
}

# herramientas del cerebro que pertenecen a cada módulo (si el módulo está apagado, el cerebro no las ve)
HERRAMIENTAS = {
    "control": {"ventanas", "procesos", "archivos", "pulsar_teclas", "poner_volumen", "ejecutar_comando", "escribir_texto"},
    "vision": {"mirar_pantalla", "controlar_ordenador"},
    "supervision": {"supervision"},
    "tareas": {"tarea_autonoma", "gestionar_tareas"},
    "memoria": {"recordar", "consultar_memoria", "editar_recuerdo", "olvidar", "buscar_conversaciones"},
    "comunicacion": {"enviar_whatsapp", "enviar_email", "guardar_contacto"},
    "spotify": {"spotify", "reconocer_cancion"},
    "integraciones": {"github", "home_assistant", "discord"},
    "agentes": {"equipo_agentes"},
    "portapapeles": {"portapapeles"},
    "buscador": {"buscar_archivos"},
    "habilidades": {"crear_habilidad", "usar_habilidad", "gestionar_habilidades"},
    "automatizaciones": {"crear_automatizacion", "gestionar_automatizaciones"},
    "iniciativa": {"iniciativa"},
}


class Gestor:
    def __init__(self, cfg, guardar_config=None):
        self.cfg = cfg
        self.guardar_config = guardar_config
        self.errores = {m: collections.deque(maxlen=20) for m in MODULOS}
        self.estado = {m: "inactivo" for m in MODULOS}
        self.consumo = {}  # medido de verdad: id -> texto
        self.lock = threading.Lock()

    def activo(self, mid):
        conf = self.cfg.get("modulos", {})
        return bool(conf.get(mid, MODULOS[mid][4])) if mid in MODULOS else True

    def activar(self, mid, valor):
        if mid not in MODULOS:
            raise KeyError(mid)
        conf = dict(self.cfg.get("modulos", {}))
        conf[mid] = bool(valor)
        self.cfg["modulos"] = conf
        if self.guardar_config:
            self.guardar_config({"modulos": conf})

    def herramienta_permitida(self, nombre):
        for mid, hs in HERRAMIENTAS.items():
            if nombre in hs and not self.activo(mid):
                return False
        return True

    def marcar(self, mid, estado):
        self.estado[mid] = estado

    def error(self, mid, texto):
        with self.lock:
            self.errores.setdefault(mid, collections.deque(maxlen=20)).append((time.strftime("%d/%m %H:%M"), str(texto)[:200]))
        self.estado[mid] = "error"

    def medido(self, mid, texto):
        self.consumo[mid] = texto

    @staticmethod
    def dependencia_ok(dep):
        try:
            return importlib.util.find_spec(dep) is not None
        except Exception:
            return False

    def informe(self):
        res = []
        for mid, (nombre, desc, deps, permisos, _def, aprox) in MODULOS.items():
            faltan = [d for d in deps if not self.dependencia_ok(d)]
            on = self.activo(mid)
            est = "desactivado" if not on else ("falta " + ", ".join(faltan) if faltan else self.estado.get(mid, "inactivo"))
            res.append({"id": mid, "nombre": nombre, "descripcion": desc, "activo": on, "estado": est,
                        "dependencias": deps, "permisos": permisos, "consumo": self.consumo.get(mid, aprox),
                        "medido": mid in self.consumo, "errores": list(self.errores.get(mid, []))[-5:]})
        return res


class Monitor:
    """Mide de verdad el consumo de Wiko y del sistema. Muestras ligeras cada 30 s (o cuando la ventana lo pide)."""

    def __init__(self):
        import psutil

        self.ps = psutil
        self.yo = psutil.Process(os.getpid())
        self._ult = None  # (instante, tiempos de CPU del sistema, tiempos de Wiko) para medir por diferencias
        self._cpu = (0.0, 0.0)
        self._procs = {}
        self._temp = (0, None)
        self._medir_cpu()
        self.historial = collections.deque(maxlen=240)  # 2 h a 30 s
        self._gpu = (0, None)
        self.modo = lambda: "normal"

    def _medir_cpu(self):
        """CPU del sistema y de Wiko calculada con diferencias propias: no se pisa aunque pregunten varios a la vez."""
        ps = self.ps
        ahora = time.time()
        t = ps.cpu_times()
        try:
            y = self.yo.cpu_times()
            yo = y.user + y.system
        except Exception:
            yo = 0.0
        if self._ult and ahora - self._ult[0] >= 0.5:
            t0, tt, y0 = self._ult
            total = sum(t) - sum(tt)
            ocioso = (t.idle - tt.idle) if hasattr(t, "idle") else 0
            sist = max(0.0, min(100.0, 100.0 * (total - ocioso) / total)) if total > 0 else 0.0
            nucleos = ps.cpu_count() or 1
            wiko = max(0.0, min(100.0, 100.0 * (yo - y0) / ((ahora - t0) * nucleos)))
            self._cpu = (sist, wiko)
            self._ult = (ahora, t, yo)
        elif not self._ult:
            self._ult = (ahora, t, yo)
        return self._cpu

    def top_cpu(self, n=4):
        """Programas que más CPU usan desde la última consulta."""
        ps, res, vivos = self.ps, [], set()
        for p in ps.process_iter(["pid", "name"]):
            vivos.add(p.pid)
            obj = self._procs.get(p.pid)
            if obj is None:
                self._procs[p.pid] = p
                try:
                    p.cpu_percent(None)
                except Exception:
                    pass
                continue
            try:
                v = obj.cpu_percent(None) / (ps.cpu_count() or 1)
                if v > 0.5 and p.info["name"] not in ("System Idle Process", "Idle"):
                    res.append({"nombre": (p.info["name"] or "?").replace(".exe", ""), "cpu": round(v, 1)})
            except Exception:
                pass
        self._procs = {k: v for k, v in self._procs.items() if k in vivos}
        agrup = {}
        for r in res:
            agrup[r["nombre"]] = agrup.get(r["nombre"], 0) + r["cpu"]
        return [{"nombre": k, "cpu": round(v, 1)} for k, v in sorted(agrup.items(), key=lambda kv: -kv[1])[:n]]

    def temperatura(self):
        """Temperatura de la CPU si Windows la expone (sensor ACPI). Una consulta cada 30 s como mucho."""
        if time.time() - self._temp[0] < 30:
            return self._temp[1]
        valor = None
        if sys.platform == "win32":
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                    "(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop |"
                                    " Measure-Object CurrentTemperature -Maximum).Maximum"],
                                   capture_output=True, text=True, timeout=6, creationflags=0x08000000)
                k = float((r.stdout or "").strip().replace(",", "."))
                c = k / 10 - 273.15
                valor = round(c) if 15 < c < 115 else None
            except Exception:
                valor = None
        self._temp = (time.time(), valor)
        return valor

    def info_cpu(self):
        ps = self.ps
        try:
            f = ps.cpu_freq()
            frec = round(f.current / 1000, 2) if f else None
        except Exception:
            frec = None
        return {"nucleos": ps.cpu_count(logical=False), "hilos": ps.cpu_count(), "ghz": frec,
                "por_nucleo": [round(x) for x in ps.cpu_percent(percpu=True)], "temp": self.temperatura(), "top": self.top_cpu()}

    def _ram_yo(self):
        """RAM de Wiko incluidos sus procesos hijo (la ventana WebView2)."""
        total = 0
        try:
            total = self.yo.memory_info().rss
            for h in self.yo.children(recursive=True):
                try:
                    total += h.memory_info().rss
                except Exception:
                    pass
        except Exception:
            pass
        return total / 2**20

    def gpu(self):
        """Uso de la gráfica NVIDIA (nvidia-smi), como mucho una vez cada 5 s."""
        if time.time() - self._gpu[0] < 5:
            return self._gpu[1]
        dato = None
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
                               creationflags=0x08000000 if sys.platform == "win32" else 0)
            u, mu, mt, t = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
            dato = {"uso": int(u), "vram_mb": int(mu), "vram_total_mb": int(mt), "temp": int(t)}
        except Exception:
            dato = None
        self._gpu = (time.time(), dato)
        return dato

    def bateria(self):
        try:
            b = self.ps.sensors_battery()
            return {"porcentaje": round(b.percent), "enchufado": bool(b.power_plugged)} if b else None
        except Exception:
            return None

    def muestra(self, con_gpu=False):
        sist, wiko = self._medir_cpu()
        vm = self.ps.virtual_memory()
        m = {"t": time.time(), "cpu_wiko": round(wiko, 1), "ram_wiko_mb": round(self._ram_yo()), "cpu": round(sist),
             "ram": round(vm.percent), "ram_usada_gb": round(vm.used / 2**30, 1), "ram_total_gb": round(vm.total / 2**30, 1),
             "modo": self.modo()}
        if con_gpu:
            m["gpu"] = self.gpu()
            m["cpu_info"] = self.info_cpu()
        m["bateria"] = self.bateria()
        return m

    def bucle(self, salir):
        n = 0
        while not salir.is_set():
            try:
                m = self.muestra()
                self.historial.append(m)
                for f in getattr(self, "al_medir", []):  # la iniciativa reutiliza estas medidas (sin medir otra vez)
                    f(m)
                n += 1
                if n % 4 == 0 and getattr(self, "al_top", None):  # cada 2 min, quién usa la CPU
                    self.al_top(self.top_cpu())
            except Exception:
                pass
            salir.wait(30)

    def resumen(self, minutos=60):
        """Medias reales del consumo de Wiko, en total y por modo, para comparar."""
        desde = time.time() - minutos * 60
        datos = [m for m in self.historial if m["t"] >= desde]
        if not datos:
            return {"aviso": "aún no hay medidas suficientes (se toma una cada 30 s)"}

        def media(lista, k):
            return round(sum(x[k] for x in lista) / len(lista), 1)

        por_modo = {}
        for m in datos:
            por_modo.setdefault(m["modo"], []).append(m)
        return {"minutos": minutos, "muestras": len(datos),
                "cpu_wiko_media": media(datos, "cpu_wiko"), "cpu_wiko_max": max(x["cpu_wiko"] for x in datos),
                "ram_wiko_media_mb": media(datos, "ram_wiko_mb"), "ram_wiko_max_mb": max(x["ram_wiko_mb"] for x in datos),
                "por_modo": {k: {"cpu_wiko": media(v, "cpu_wiko"), "ram_wiko_mb": media(v, "ram_wiko_mb"), "muestras": len(v)}
                             for k, v in por_modo.items()}}


def bajar_prioridad_hilo():
    """Tareas secundarias con prioridad por debajo de lo normal (no restan a juegos ni a lo que estés haciendo)."""
    if sys.platform == "win32":
        try:
            import ctypes

            k = ctypes.windll.kernel32
            k.SetThreadPriority(k.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
        except Exception:
            pass
