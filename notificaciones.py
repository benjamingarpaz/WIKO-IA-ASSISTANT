# -*- coding: utf-8 -*-
"""Notificaciones de Wiko: en la ventana y como aviso de Windows.
Categorías activables, prioridad, sonido, duración, modo no molestar y sin repeticiones."""
import collections
import threading
import time
from datetime import datetime

CATEGORIAS = {
    "universidad": "Universidad (notas, materiales, entregas)",
    "tareas": "Tareas terminadas",
    "errores": "Errores",
    "avisos": "Avisos importantes",
    "recordatorios": "Recordatorios",
    "eventos": "Eventos",
    "seguridad": "Alertas de seguridad",
    "procesos": "Procesos largos",
}
PRIORIDADES = {"baja": 0, "normal": 1, "alta": 2, "urgente": 3}
DEFECTO = {"activas": True, "categorias": {c: True for c in CATEGORIAS}, "prioridad_minima": "normal",
           "sonido": True, "duracion_s": 6, "no_molestar": False, "no_molestar_desde": "", "no_molestar_hasta": "",
           "windows": True, "sin_repetir_min": 10}


class Notificador:
    def __init__(self, cfg, guardar_config=None):
        self.cfg = cfg
        self.guardar_config = guardar_config
        self.ui = None
        self.icono = None
        self.sonar = None  # función ding
        self.recientes = {}
        self.historial = collections.deque(maxlen=50)
        self.lock = threading.Lock()
        self.modo_minimo = None  # un modo (gaming) puede subir la prioridad mínima
        self._cola, self._temporizador = {}, None

    @property
    def conf(self):
        c = dict(DEFECTO)
        c.update(self.cfg.get("notificaciones", {}))
        c["categorias"] = {**DEFECTO["categorias"], **c.get("categorias", {})}
        return c

    def ajustar(self, cambios):
        c = self.cfg.get("notificaciones", {})
        c = {**c, **cambios}
        if "categorias" in cambios:
            c["categorias"] = {**self.cfg.get("notificaciones", {}).get("categorias", {}), **cambios["categorias"]}
        self.cfg["notificaciones"] = c
        if self.guardar_config:
            self.guardar_config({"notificaciones": c})

    def en_no_molestar(self):
        c = self.conf
        if c["no_molestar"]:
            return True
        d, h = c.get("no_molestar_desde"), c.get("no_molestar_hasta")
        if d and h:
            ahora = datetime.now().strftime("%H:%M")
            return (d <= ahora < h) if d < h else (ahora >= d or ahora < h)  # p. ej. 23:00-08:00
        return False

    def notificar(self, titulo, texto="", categoria="avisos", prioridad="normal"):
        """Devuelve True si se ha mostrado."""
        c = self.conf
        p = PRIORIDADES.get(prioridad, 1)
        minima = max(PRIORIDADES.get(c["prioridad_minima"], 1), PRIORIDADES.get(self.modo_minimo or "baja", 0))
        if not c["activas"] or not c["categorias"].get(categoria, True) or p < minima:
            return False
        if self.en_no_molestar() and p < PRIORIDADES["urgente"]:
            return False
        clave = (categoria, titulo, texto)
        with self.lock:
            ahora = time.time()
            if ahora - self.recientes.get(clave, 0) < c["sin_repetir_min"] * 60:
                return False  # ya se avisó hace poco: no se repite
            self.recientes = {k: v for k, v in self.recientes.items() if ahora - v < 3600}
            self.recientes[clave] = ahora
            self.historial.append({"hora": datetime.now().strftime("%H:%M"), "titulo": titulo, "texto": texto,
                                   "categoria": categoria, "prioridad": prioridad})
        if p < PRIORIDADES["alta"]:
            # las normales se agrupan unos segundos: varias de la misma categoría salen como un único aviso
            with self.lock:
                self._cola.setdefault(categoria, []).append((titulo, texto, prioridad))
                if self._temporizador is None:
                    self._temporizador = threading.Timer(4, self._vaciar)
                    self._temporizador.daemon = True
                    self._temporizador.start()
            return True
        self._mostrar(titulo, texto, categoria, prioridad)
        return True

    def _vaciar(self):
        with self.lock:
            cola, self._cola, self._temporizador = self._cola, {}, None
        for cat, avisos in cola.items():
            if len(avisos) == 1:
                self._mostrar(*avisos[0][:2], cat, avisos[0][2])
            else:
                self._mostrar(f"{len(avisos)} avisos: {CATEGORIAS.get(cat, cat).lower()}",
                              " · ".join(a[1] or a[0] for a in avisos)[:300], cat, "normal")

    def _mostrar(self, titulo, texto, categoria, prioridad):
        c, p = self.conf, PRIORIDADES.get(prioridad, 1)
        if self.ui is not None:
            self.ui.notificacion(titulo, texto, categoria, prioridad, c["duracion_s"])
        ventana_oculta = self.ui is None or not getattr(self.ui, "visible", True)
        if c["windows"] and self.icono is not None and (ventana_oculta or p >= PRIORIDADES["alta"]):
            try:
                self.icono.notify(texto or titulo, titulo)
                if c["duracion_s"]:
                    threading.Timer(c["duracion_s"], self._quitar).start()
            except Exception:
                pass
        d = getattr(self, "discrecion", None)
        if c["sonido"] and self.sonar and not (d and d.en_llamada() and p < PRIORIDADES["urgente"]):
            try:
                self.sonar(grave=p >= PRIORIDADES["alta"])
            except Exception:
                pass
        return True

    def _quitar(self):
        try:
            self.icono.remove_notification()
        except Exception:
            pass
