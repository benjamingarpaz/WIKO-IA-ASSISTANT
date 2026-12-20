# -*- coding: utf-8 -*-
"""Credenciales cifradas con DPAPI de Windows (solo tu usuario de Windows en este PC puede descifrarlas).
Se guardan en secretos.dat; nunca en config.json ni en el registro, y la ventana nunca las recibe de vuelta."""
import base64
import json
import sys
import threading
from pathlib import Path

ARCHIVO = Path(__file__).resolve().parent / "secretos.dat"
_lock = threading.Lock()


def _dpapi(datos: bytes, cifrar: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(datos, len(datos))
    entrada, salida = BLOB(len(datos), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    # 0x1 = CRYPTPROTECT_UI_FORBIDDEN
    if not fn(ctypes.byref(entrada), None, None, None, None, 0x1, ctypes.byref(salida)):
        raise OSError("DPAPI no ha podido " + ("cifrar" if cifrar else "descifrar"))
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        kernel32.LocalFree(salida.pbData)


def disponible():
    return sys.platform == "win32"


def _leer():
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except Exception:
        return {}


def guardar(nombre, valor):
    if not disponible():
        raise OSError("el cifrado de credenciales solo funciona en Windows")
    with _lock:
        d = _leer()
        if valor:
            d[nombre] = base64.b64encode(_dpapi(valor.encode("utf-8"), True)).decode()
        else:
            d.pop(nombre, None)
        ARCHIVO.write_text(json.dumps(d, indent=1), encoding="utf-8")


def obtener(nombre, defecto=""):
    d = _leer().get(nombre)
    if not d or not disponible():
        return defecto
    try:
        return _dpapi(base64.b64decode(d), False).decode("utf-8")
    except Exception:
        return defecto


def tiene(nombre):
    return nombre in _leer()


def borrar(nombre):
    guardar(nombre, "")


def migrar_config(cfg, guardar_config):
    """Pasa la clave de Gemini que estaba en texto plano en config.json a secretos.dat (cifrada)."""
    clave = cfg.get("gemini_api_key", "")
    if clave and disponible():
        try:
            guardar("gemini_api_key", clave)
            if obtener("gemini_api_key") == clave:
                guardar_config({"gemini_api_key": ""})
                return True
        except Exception:
            return False
    return False
