# -*- coding: utf-8 -*-
"""Comunicación discreta: decide si un mensaje de Wiko se dice en voz alta, con un ding o solo por escrito.

Niveles (config "nivel_voz"):
- silencioso: nunca habla por su cuenta; todo va a la ventana (y a una notificación si es importante).
- discreto:   voz solo para preguntas, respuestas con información que pediste y alertas; lo rutinario es un ding.
- normal:     conversación natural, sin excesos.

Además: no habla durante una llamada (otra app usando el micrófono) y, si otra app está sonando, lo que no
has pedido tú (avisos, recordatorios, tareas terminadas) va por escrito en vez de por voz."""
import re
import sys
import time

RUTINA = re.compile(
    r"^(Abriendo|Aquí tiene|Le abro|Hecho|Listo|Cerrando|Buscando|Poniendo|Le pongo|Para eso estoy|Un placer|Siempre a mano|"
    r"A su servicio|Anotado|Cancelado|Entendido|Enseguida|Como prefiera|Minimizada|Maximizada|Escritorio despejado|Copiado|"
    r"Movido|Carpeta .* creada|Archivo .* creado|Ahora se llama|Lo recordaré|Recuerdo actualizado|Olvidado|Volumen al|"
    r"Modo .* activado|Módulo .* (activado|desactivado)|Guardad[oa]|Añadida|Tarea en pausa|Sigo con la tarea|Tarea cancelada|"
    r"Enviado|Correo enviado|Publicado|Dejo de escuchar|De vuelta|¿Sí|Dígame|Le escucho)", re.I)
ALERTA = re.compile(r"(no he podido|ha fallado|error|falla|cuidado|atención|urgente|peligro|sin conexión|no me llega)", re.I)


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


class Discrecion:
    def __init__(self, cfg):
        self.cfg = cfg
        self.ultima_orden = 0.0  # cuándo habló el usuario por última vez
        self._cache = {}

    @property
    def nivel(self):
        n = self.cfg.get("nivel_voz")
        if n in ("silencioso", "discreto", "normal"):
            return n
        return "discreto" if self.cfg.get("respuestas_cortas", True) else "normal"  # compatibilidad con el ajuste antiguo

    def orden_recibida(self):
        self.ultima_orden = time.time()

    def es_respuesta(self):
        """¿Lo que va a decir responde a algo que el usuario acaba de pedir (o es espontáneo)?"""
        return time.time() - self.ultima_orden < 90

    # ---------------------------------------------------------------- contexto del ordenador (caché de 3 s)
    def _cacheado(self, clave, fn):
        t, v = self._cache.get(clave, (0, None))
        if time.time() - t < 3:
            return v
        try:
            v = fn()
        except Exception:
            v = False
        self._cache[clave] = (time.time(), v)
        return v

    def en_llamada(self):
        """Otra aplicación (Discord, Teams, Zoom, WhatsApp...) está usando el micrófono ahora mismo."""
        if not self.cfg.get("respetar_llamadas", True) or sys.platform != "win32":
            return False
        return self._cacheado("llamada", _micro_en_uso_por_otros)

    def audio_ajeno(self):
        """Otra aplicación está reproduciendo sonido (música, vídeo...). Necesita pycaw; sin él devuelve False."""
        if not self.cfg.get("respetar_audio", True) or sys.platform != "win32":
            return False
        return self._cacheado("audio", _otra_app_suena)

    # ---------------------------------------------------------------- decisión
    def decidir(self, texto, tono="normal"):
        """Devuelve 'voz', 'ding' o 'texto'."""
        pregunta = "?" in texto.replace("¿Sí", "").replace("¿sí", "")
        alerta = tono == "urgente" or bool(ALERTA.search(texto))
        rutina = bool(RUTINA.match(texto)) and len(texto) < 80 and not pregunta
        respuesta = self.es_respuesta()
        if self.en_llamada() and tono != "urgente":
            return "texto"  # en una llamada no suena nada (tampoco el ding)
        nivel = self.nivel
        if nivel == "silencioso":
            return "texto" if not (pregunta and respuesta) else "ding"
        if not respuesta and self.audio_ajeno() and not alerta:
            return "texto"  # aviso espontáneo con música/vídeo sonando: por escrito
        if nivel == "discreto":
            if rutina:
                return "ding"
            return "voz"
        return "voz"  # normal

    @staticmethod
    def resumen_hablado(texto, max_chars=320):
        """Las respuestas largas se dicen resumidas (primeras frases) y el texto completo queda en la ventana."""
        if len(texto) <= max_chars:
            return texto, False
        frases = re.split(r"(?<=[.!?])\s+", texto)
        dicho = ""
        for f in frases:
            if len(dicho) + len(f) > max_chars and dicho:
                break
            dicho += (" " if dicho else "") + f
        return dicho.strip() + " Le dejo el resto en la ventana.", True


def _micro_en_uso_por_otros():
    """Windows anota qué programas usan el micrófono: LastUsedTimeStop = 0 significa 'en uso ahora'."""
    import winreg

    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    propios = ("python", "pythonw", "wiko", "jarvis")

    def revisar(ruta):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ruta) as k:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    i += 1
                    if sub == "NonPackaged":
                        if revisar(ruta + "\\NonPackaged"):
                            return True
                        continue
                    if any(p in sub.lower() for p in propios):
                        continue
                    try:
                        with winreg.OpenKey(k, sub) as s:
                            parada, _ = winreg.QueryValueEx(s, "LastUsedTimeStop")
                            inicio, _ = winreg.QueryValueEx(s, "LastUsedTimeStart")
                            if parada == 0 and inicio:
                                return True
                    except OSError:
                        continue
        except OSError:
            return False
        return False

    return revisar(base)


def _otra_app_suena():
    import os

    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    yo = os.getpid()
    for s in AudioUtilities.GetAllSessions():
        try:
            if s.Process is None or s.ProcessId == yo:
                continue
            medidor = s._ctl.QueryInterface(IAudioMeterInformation)
            if medidor.GetPeakValue() > 0.01:
                return True
        except Exception:
            continue
    return False
