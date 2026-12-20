# -*- coding: utf-8 -*-
"""Vigilantes opcionales (apagados por defecto):

- Supervisión de pantalla: solo si se activa expresamente. Cada N segundos hace una miniatura de 64x36 en gris
  (barato) y SOLO si la pantalla ha cambiado bastante manda una captura reducida a Gemini para ver si hay un
  error o algo importante. Las capturas no se guardan en disco. Se suspende jugando, en modo gaming y con batería.
- Seguridad: una revisión por minuto de procesos nuevos lanzados desde carpetas temporales o de descargas,
  procesos que acaparan la CPU y puertos nuevos escuchando conexiones."""
import base64
import io
import json
import os
import threading
import time

from modulos import bajar_prioridad_hilo


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


class Supervisor:
    def __init__(self, asistente):
        self.a = asistente
        self.hilo = None
        self.parar = threading.Event()
        self.anterior = None
        self.ultimo_aviso = ""
        self.revisiones = 0
        self.analisis = 0

    @property
    def intervalo(self):
        return max(10, int(self.a.cfg.get("supervision_intervalo_s", 30)))

    def activo(self):
        return self.hilo is not None and self.hilo.is_alive()

    def iniciar(self):
        if self.activo():
            return
        self.parar.clear()
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="supervision")
        self.hilo.start()
        self.a.gestor.marcar("supervision", "activo")

    def detener(self):
        self.parar.set()
        self.anterior = None
        self.a.gestor.marcar("supervision", "inactivo")

    def _permitido_ahora(self):
        aj = self.a.modos.ajustes()
        return aj.get("supervision", True) and not getattr(self.a.oido, "por_juego", False) and not self.a.parada.is_set()

    @staticmethod
    def _miniatura():
        from PIL import ImageGrab

        img = ImageGrab.grab()
        return img, list(img.convert("L").resize((64, 36)).getdata())

    def _bucle(self):
        bajar_prioridad_hilo()
        while not self.parar.wait(self.intervalo):
            if not self._permitido_ahora():
                continue
            try:
                img, mini = self._miniatura()
                self.revisiones += 1
                if self.anterior is not None:
                    cambio = sum(abs(x - y) for x, y in zip(mini, self.anterior)) / len(mini)
                    if cambio >= float(self.a.cfg.get("supervision_umbral", 12)):
                        self._analizar(img)
                self.anterior = mini
                del img
            except Exception as e:
                self.a.gestor.error("supervision", e)
                _log(f"supervisión: {e}")

    def _analizar(self, img):
        c = self.a.cerebro
        if not c.g.listo:
            return
        img.thumbnail((1024, 1024))
        b = io.BytesIO()
        img.convert("RGB").save(b, "JPEG", quality=60)
        cuerpo = {"contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(b.getvalue()).decode()}},
            {"text": "Eres un asistente que vigila la pantalla del usuario. ¿Aparece un mensaje de error, una advertencia, una "
                     "descarga o proceso terminado, o algo que requiera su atención? Ignora lo normal (vídeos, webs, juegos, "
                     "documentos). JSON: {\"importante\": bool, \"aviso\": \"frase corta en español\"}"}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json", "maxOutputTokens": 120}}
        self.analisis += 1
        r = c.g.generar(c._modelo(), cuerpo, timeout=30)
        texto = " ".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if "text" in p)
        d = json.loads(texto)
        if d.get("importante") and d.get("aviso") and d["aviso"] != self.ultimo_aviso:
            self.ultimo_aviso = d["aviso"]
            self.a.notificador.notificar("En pantalla", d["aviso"], "avisos", "normal")


class Seguridad:
    CARPETAS_RARAS = ("\\appdata\\local\\temp\\", "\\downloads\\", "\\temp\\", "\\$recycle.bin\\")

    def __init__(self, asistente):
        self.a = asistente
        self.hilo = None
        self.parar = threading.Event()
        self.vistos = set()
        self.puertos = None
        self.cpu_alta = {}
        self.avisos = []

    def activo(self):
        return self.hilo is not None and self.hilo.is_alive()

    def iniciar(self):
        if self.activo():
            return
        import psutil

        self.vistos = {p.pid for p in psutil.process_iter()}
        self.puertos = self._puertos()
        self.parar.clear()
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="seguridad")
        self.hilo.start()
        self.a.gestor.marcar("seguridad", "activo")

    def detener(self):
        self.parar.set()
        self.a.gestor.marcar("seguridad", "inactivo")

    @staticmethod
    def _puertos():
        import psutil

        try:
            return {(c.laddr.port, c.pid) for c in psutil.net_connections("inet") if c.status == "LISTEN"}
        except Exception:
            return set()

    def _avisar(self, texto):
        self.avisos.append((time.strftime("%H:%M"), texto))
        self.avisos = self.avisos[-30:]
        self.a.notificador.notificar("Seguridad", texto, "seguridad", "alta")
        _log(f"seguridad: {texto}")

    def revisar(self):
        import psutil

        actuales = set()
        for p in psutil.process_iter(["pid", "name", "exe", "cpu_percent"]):
            actuales.add(p.info["pid"])
            if p.info["pid"] not in self.vistos:
                exe = (p.info.get("exe") or "").lower()
                if any(c in exe for c in self.CARPETAS_RARAS) and exe.endswith(".exe"):
                    self._avisar(f"Se ha abierto {p.info['name']} desde una carpeta temporal o de descargas.")
            cpu = (p.info.get("cpu_percent") or 0) / (psutil.cpu_count() or 1)
            if cpu > 40 and p.info["name"] not in ("System Idle Process", "Idle"):
                self.cpu_alta[p.info["pid"]] = self.cpu_alta.get(p.info["pid"], 0) + 1
                if self.cpu_alta[p.info["pid"]] == 3:
                    self._avisar(f"{p.info['name']} lleva un rato usando mucha CPU ({cpu:.0f} %).")
            else:
                self.cpu_alta.pop(p.info["pid"], None)
        self.vistos = actuales
        nuevos = self._puertos()
        if self.puertos is not None:
            for puerto, pid in nuevos - self.puertos:
                try:
                    nombre = psutil.Process(pid).name() if pid else "?"
                except Exception:
                    nombre = "?"
                self._avisar(f"{nombre} ha empezado a aceptar conexiones en el puerto {puerto}.")
        self.puertos = nuevos

    def _bucle(self):
        bajar_prioridad_hilo()
        while not self.parar.wait(60):
            if getattr(self.a.oido, "por_juego", False):
                continue
            try:
                self.revisar()
            except Exception as e:
                self.a.gestor.error("seguridad", e)


def pid_actual():
    return os.getpid()
