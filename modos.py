# -*- coding: utf-8 -*-
"""Modos (perfiles) de Wiko. Cada uno cambia de verdad cómo trabaja: instrucciones del cerebro, pasos permitidos,
refresco del panel, animaciones, supervisión, notificaciones y uso de la gráfica.
Los valores de cada modo se pueden cambiar en config.json → "modos_config"."""

MODOS = {
    "normal": {
        "nombre": "Normal", "icono": "◉", "descripcion": "Asistente del día a día: preguntas y órdenes.",
        "prompt": "", "pasos": 5, "refresco_panel_s": 2, "animaciones": True, "supervision": True,
        "notif_minima": "baja", "liberar_gpu": False, "seguridad": False,
    },
    "desarrollador": {
        "nombre": "Desarrollador", "icono": "</>", "descripcion": "Código, depuración, scripts, terminal y proyectos.",
        "prompt": "MODO DESARROLLADOR: el usuario está programando (Java, Python, SQL, R...). Da respuestas técnicas precisas; "
                  "si pregunta por un error, pide o mira la pantalla y explica la causa y el arreglo. Puedes abrir IDEs, carpetas de "
                  "proyectos y proponer comandos (siempre con confirmación). En voz, resume; el código va a la ventana.",
        "pasos": 8, "refresco_panel_s": 2, "animaciones": True, "supervision": True,
        "notif_minima": "normal", "liberar_gpu": False, "seguridad": False,
    },
    "investigador": {
        "nombre": "Investigador", "icono": "⌕", "descripcion": "Búsqueda, análisis, contraste de fuentes e informes.",
        "prompt": "MODO INVESTIGADOR: para datos usa buscar_respuesta; para temas amplios ofrece o lanza tarea_autonoma de tipo "
                  "investigacion (contrasta varias fuentes y guarda un informe). Distingue hechos de opiniones y cita de dónde sale.",
        "pasos": 8, "refresco_panel_s": 3, "animaciones": True, "supervision": False,
        "notif_minima": "normal", "liberar_gpu": False, "seguridad": False,
    },
    "gaming": {
        "nombre": "Gaming", "icono": "🎮", "descripcion": "Mínimo consumo: sin animaciones, sin supervisión, gráfica libre.",
        "prompt": "MODO GAMING: el usuario está jugando. Responde en una frase y no abras ventanas salvo que lo pida.",
        "pasos": 3, "refresco_panel_s": 15, "animaciones": False, "supervision": False,
        "notif_minima": "alta", "liberar_gpu": True, "seguridad": False, "indexar": False, "portapapeles": True,
    },
    "autonomo": {
        "nombre": "Autónomo", "icono": "⟳", "descripcion": "Tareas complejas con planificación y verificación.",
        "prompt": "MODO AUTÓNOMO: ante objetivos de varios pasos, planifica, ejecuta, comprueba cada resultado y corrige. "
                  "Para trabajos largos usa tarea_autonoma (corre en segundo plano y se puede pausar o cancelar). "
                  "Lo irreversible, los envíos y los borrados siguen necesitando la confirmación del usuario.",
        "pasos": 12, "refresco_panel_s": 2, "animaciones": True, "supervision": True,
        "notif_minima": "baja", "liberar_gpu": False, "seguridad": False,
    },
    "seguridad": {
        "nombre": "Seguridad", "icono": "⛨", "descripcion": "Vigila procesos, conexiones y actividad sospechosa.",
        "prompt": "MODO SEGURIDAD: si te pregunta por algo raro, usa procesos y explica qué es cada programa sospechoso. "
                  "Nunca cierres nada sin confirmación.",
        "pasos": 5, "refresco_panel_s": 3, "animaciones": True, "supervision": False,
        "notif_minima": "normal", "liberar_gpu": False, "seguridad": True,
    },
    "administrador": {
        "nombre": "Administrador", "icono": "⚙", "descripcion": "Gestionar Windows, archivos, servicios y configuración.",
        "prompt": "MODO ADMINISTRADOR: ayuda a gestionar Windows: archivos, procesos, servicios y ajustes. Puedes proponer comandos "
                  "de PowerShell para consultar o cambiar configuración (el usuario confirma cada uno).",
        "pasos": 8, "refresco_panel_s": 3, "animaciones": True, "supervision": True,
        "notif_minima": "normal", "liberar_gpu": False, "seguridad": False,
    },
}
AHORRO = {"refresco_panel_s": 10, "animaciones": False, "supervision": False}  # con batería, si el ahorro está activado


class Modos:
    def __init__(self, cfg, guardar_config=None):
        self.cfg = cfg
        self.guardar_config = guardar_config
        self.en_bateria = False
        self.al_cambiar = []  # funciones(modo, ajustes) a avisar

    @property
    def actual(self):
        m = self.cfg.get("modo", "normal")
        return m if m in MODOS else "normal"

    def ajustes(self, modo=None):
        modo = modo or self.actual
        a = dict(MODOS[modo])
        a.update(self.cfg.get("modos_config", {}).get(modo, {}))
        if self.en_bateria and self.cfg.get("ahorro_bateria", True):
            a.update(AHORRO)
            a["ahorro"] = True
        if not self.cfg.get("animaciones", True):
            a["animaciones"] = False
        return a

    def cambiar(self, modo):
        if modo not in MODOS:
            raise ValueError(f"no conozco el modo {modo}")
        self.cfg["modo"] = modo
        if self.guardar_config:
            self.guardar_config({"modo": modo})
        self._avisar()
        return MODOS[modo]["nombre"]

    def bateria(self, en_bateria):
        if en_bateria != self.en_bateria:
            self.en_bateria = en_bateria
            self._avisar()

    def _avisar(self):
        for f in self.al_cambiar:
            try:
                f(self.actual, self.ajustes())
            except Exception:
                pass

    def lista(self):
        return [{"id": k, "nombre": v["nombre"], "icono": v["icono"], "descripcion": v["descripcion"],
                 "activo": k == self.actual, "ajustes": {x: y for x, y in self.ajustes(k).items() if x not in ("prompt", "nombre", "icono", "descripcion")}}
                for k, v in MODOS.items()]
