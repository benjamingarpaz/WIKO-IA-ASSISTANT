# -*- coding: utf-8 -*-
"""Núcleo de eventos de Wiko: los módulos se avisan entre sí sin comprobar nada en bucle.

- Bus: emitir("descarga_terminada", ruta=...) llama a los suscritos en un grupo pequeño de hilos (máx. 2 a la vez).
- Vigilante de carpetas: usa FindFirstChangeNotification de Windows; el hilo duerme en WaitForMultipleObjects
  hasta que Windows avisa de un cambio (0 % de CPU en reposo). Al despertar mira solo esa carpeta.

Eventos que se emiten: inicio, app_abierta(nombre), app_cerrada(nombre), archivo_nuevo(ruta, carpeta),
descarga_terminada(ruta), tarea_terminada(id, estado, objetivo), modo(modo), bateria(enchufado)."""
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


class Bus:
    def __init__(self, max_hilos=2):
        self.subs = {}
        self.pool = ThreadPoolExecutor(max_workers=max_hilos, thread_name_prefix="evento")
        self.lock = threading.Lock()

    def suscribir(self, evento, fn):
        with self.lock:
            self.subs.setdefault(evento, []).append(fn)

    def emitir(self, evento, **datos):
        for fn in list(self.subs.get(evento, [])) + list(self.subs.get("*", [])):
            self.pool.submit(self._llamar, fn, evento, datos)

    @staticmethod
    def _llamar(fn, evento, datos):
        try:
            fn(evento, **datos)
        except Exception as e:
            _log(f"evento {evento}: {e}")


TEMPORALES = (".crdownload", ".part", ".tmp", ".partial", ".download", ".opdownload", "~$")


class Vigilante:
    """Vigila carpetas (sin subcarpetas, salvo que se pida) y emite archivo_nuevo / descarga_terminada."""

    def __init__(self, bus):
        self.bus = bus
        self.carpetas = {}  # ruta -> {"recursivo": bool, "visto": {nombre: (tamaño, mtime)}}
        self.hilo = None
        self.parar = threading.Event()
        self.pausado = threading.Event()  # modo gaming: se ignoran los avisos
        self._cambio = threading.Event()

    def vigilar(self, ruta, recursivo=False):
        ruta = str(Path(ruta))
        if not os.path.isdir(ruta) or ruta in self.carpetas:
            return
        self.carpetas[ruta] = {"recursivo": recursivo, "visto": self._listar(ruta)}
        self._cambio.set()

    @staticmethod
    def _listar(ruta):
        res = {}
        try:
            with os.scandir(ruta) as it:
                for e in it:
                    if e.is_file():
                        st = e.stat()
                        res[e.name] = (st.st_size, st.st_mtime)
        except OSError:
            pass
        return res

    def iniciar(self):
        if sys.platform != "win32" or (self.hilo and self.hilo.is_alive()):
            return
        self.parar.clear()
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="vigilante")
        self.hilo.start()

    def detener(self):
        self.parar.set()

    def _bucle(self):
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.FindFirstChangeNotificationW.restype = wintypes.HANDLE
        k.FindFirstChangeNotificationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
        k.FindNextChangeNotification.argtypes = [wintypes.HANDLE]
        k.FindCloseChangeNotification.argtypes = [wintypes.HANDLE]
        k.WaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD]
        FILTRO = 0x1 | 0x8 | 0x10  # nombre de archivo, tamaño, última escritura
        INVALIDO = wintypes.HANDLE(-1).value
        while not self.parar.is_set():
            self._cambio.clear()
            rutas = list(self.carpetas)[:60]
            handles, mapa = [], []
            for r in rutas:
                h = k.FindFirstChangeNotificationW(r, bool(self.carpetas[r]["recursivo"]), FILTRO)
                if h and h != INVALIDO:
                    handles.append(h)
                    mapa.append(r)
            if not handles:
                self.parar.wait(60)
                continue
            arr = (wintypes.HANDLE * len(handles))(*handles)
            try:
                while not self.parar.is_set() and not self._cambio.is_set():
                    # espera de verdad (sin consumir) hasta 30 s; el tiempo máximo solo sirve para poder parar
                    r = k.WaitForMultipleObjects(len(handles), arr, False, 30000)
                    if r == 0x102:  # WAIT_TIMEOUT
                        continue
                    i = r - 0
                    if 0 <= i < len(handles):
                        time.sleep(1.5)  # deja que termine de escribirse
                        if not self.pausado.is_set():
                            self._revisar(mapa[i])
                        k.FindNextChangeNotification(handles[i])
                    else:
                        break
            finally:
                for h in handles:
                    k.FindCloseChangeNotification(h)

    def _revisar(self, ruta):
        info = self.carpetas.get(ruta)
        if not info:
            return
        ahora = self._listar(ruta)
        antes = info["visto"]
        info["visto"] = ahora
        es_descargas = Path(ruta).name.lower() in ("downloads", "descargas")
        for nombre, (tam, _mt) in ahora.items():
            if nombre.lower().endswith(TEMPORALES) or nombre.startswith("~$") or tam == 0:
                continue
            nuevo = nombre not in antes
            # una descarga de Chrome/Edge aparece como .crdownload y luego se renombra: también cuenta como nuevo
            if nuevo:
                p = os.path.join(ruta, nombre)
                self.bus.emitir("archivo_nuevo", ruta=p, carpeta=ruta)
                if es_descargas:
                    self.bus.emitir("descarga_terminada", ruta=p)
        if info["recursivo"]:
            self.bus.emitir("carpeta_cambiada", carpeta=ruta)
