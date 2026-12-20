# -*- coding: utf-8 -*-
"""Control de Windows para Wiko: ventanas, procesos, volumen exacto, teclas y archivos.
Lo sensible (borrar, mover, cerrar procesos) lo confirma el asistente antes; aquí solo se hace."""
import ctypes
import os
import re
import shutil
import sys
import time
import unicodedata
from pathlib import Path

ES_WINDOWS = sys.platform == "win32"
if ES_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # copia propia: los tipos no afectan a otros módulos
    H = wintypes.HWND
    for _n, _a, _r in [("GetWindowTextLengthW", [H], ctypes.c_int), ("GetWindowTextW", [H, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                       ("IsWindowVisible", [H], wintypes.BOOL), ("GetWindow", [H, wintypes.UINT], H),
                       ("GetWindowThreadProcessId", [H, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
                       ("ShowWindow", [H, ctypes.c_int], wintypes.BOOL), ("SetForegroundWindow", [H], wintypes.BOOL),
                       ("IsIconic", [H], wintypes.BOOL), ("PostMessageW", [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
                       ("GetForegroundWindow", [], H)]:
        _f = getattr(user32, _n)
        _f.argtypes, _f.restype = _a, _r


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# ------------------------------------------------------------------ carpetas del usuario
# Contexto que fija el cerebro antes de cada operación: último archivo tocado y asignaturas (código de carpeta → alias)
_CTX = {"ultimo": None, "asignaturas": {}}
_OPS = []  # historial de renombrados/movimientos para poder deshacer (lo último al final)

REFERENCIAS = {"ultimo", "ultima", "ultimo archivo", "ultimo_archivo", "ultima captura", "ultima_captura", "la captura",
               "captura", "esa captura", "esta captura", "la ultima captura", "el archivo", "ese archivo", "este archivo",
               "eso", "esto", "ese", "esa", "este", "esta", "lo", "la", "el ultimo", "la ultima", "el ultimo archivo"}

ALIAS = {  # nombre normalizado → clave de carpetas_conocidas
    "escritorio": "escritorio", "desktop": "escritorio", "mi escritorio": "escritorio",
    "descargas": "descargas", "downloads": "descargas", "download": "descargas",
    "documentos": "documentos", "documents": "documentos", "mis documentos": "documentos",
    "imagenes": "imagenes", "pictures": "imagenes", "fotos": "imagenes", "mis imagenes": "imagenes",
    "capturas": "capturas", "capturas wiko": "capturas", "captures": "capturas", "screenshots": "capturas",
    "capturas de pantalla": "capturas", "pantallazos": "capturas", "capturas jarvis": "capturas",
    "musica": "musica", "music": "musica", "videos": "videos", "usuario": "usuario", "home": "usuario",
    "uni": "uni", "universidad": "uni", "carrera": "uni",
}


def fijar_contexto(ultimo=None, asignaturas=None):
    _CTX["ultimo"] = str(ultimo) if ultimo else None
    if asignaturas is not None:
        _CTX["asignaturas"] = asignaturas or {}


def carpetas_conocidas():
    home = Path.home()

    def primera(*ps):
        for p in ps:
            if p.is_dir():
                return p
        return ps[0]

    try:
        from funciones import carpeta_imagenes

        imagenes = carpeta_imagenes()
    except Exception:
        imagenes = primera(home / "OneDrive" / "Imágenes", home / "OneDrive" / "Pictures", home / "Pictures")
    return {
        "escritorio": primera(home / "OneDrive" / "Desktop", home / "OneDrive" / "Escritorio", home / "Desktop"),
        "descargas": home / "Downloads",
        "documentos": primera(home / "OneDrive" / "Documents", home / "OneDrive" / "Documentos", home / "Documents"),
        "imagenes": imagenes,
        "capturas": imagenes / "Capturas Wiko",
        "musica": home / "Music",
        "videos": home / "Videos",
        "usuario": home,
    }


def nombre_amigable(carpeta):
    """'C:/Users/benja/OneDrive/Desktop' → 'el escritorio'; otras carpetas, por su nombre."""
    c = os.path.normcase(os.path.normpath(str(carpeta)))
    nombres = {"escritorio": "el escritorio", "descargas": "Descargas", "documentos": "Documentos", "imagenes": "Imágenes",
               "capturas": "Capturas Wiko", "musica": "Música", "videos": "Vídeos"}
    for k, p in carpetas_conocidas().items():
        if k in nombres and os.path.normcase(os.path.normpath(str(p))) == c:
            return nombres[k]
    return Path(carpeta).name


def ultima_captura():
    try:
        return str(max(carpetas_conocidas()["capturas"].glob("*.png"), key=lambda p: p.stat().st_mtime))
    except (ValueError, OSError):
        return None


def _clave(t):
    return re.sub(r"\s+", " ", re.sub(r"[_\-.]+", " ", _norm(t))).strip()


def _hijo_parecido(carpeta, nombre):
    """Busca dentro de 'carpeta' un elemento que se llame como 'nombre' sin importar mayúsculas, tildes, guiones
    ni extensión. Si no hay uno exacto, acepta el único que empiece por / contenga ese nombre."""
    try:
        hijos = list(Path(carpeta).iterdir())
    except OSError:
        return None
    k = _clave(nombre)
    if not k:
        return None
    for criterio in (lambda h: _clave(h.name) == k, lambda h: _clave(h.stem) == k):
        hits = [h for h in hijos if criterio(h)]
        if len(hits) == 1:
            return hits[0]
    for criterio in (lambda h: _clave(h.name).startswith(k), lambda h: k in _clave(h.name)):
        hits = [h for h in hijos if criterio(h)]
        if len(hits) == 1:
            return hits[0]
    return None


def _carpeta_asignatura(base_uni, nombre):
    """'Bases de Datos' o 'bases' → carpeta BD (según los alias de config)."""
    k = _clave(nombre)
    for codigo, alias in (_CTX.get("asignaturas") or {}).items():
        if k in {_clave(codigo), *(_clave(a) for a in alias)}:
            p = Path(base_uni) / codigo
            if p.is_dir():
                return p
    return _hijo_parecido(base_uni, nombre)


def _dentro_de_home(p):
    home = os.path.normcase(os.path.normpath(str(Path.home())))
    try:
        return os.path.commonpath([home, os.path.normcase(os.path.normpath(str(p)))]) == home
    except ValueError:  # otra unidad
        return False


def resolver(ruta, base_uni=None):
    """Convierte 'escritorio/apuntes.pdf', 'capturas/x.png', 'uni/bases de datos/...', 'ultimo', '~/x' o una ruta completa
    en Path. Corrige mayúsculas, tildes y nombres aproximados carpeta a carpeta. Solo dentro de la carpeta del usuario.
    Si algo no existe devuelve la ruta tal cual (para crear); localizar() es la que busca de verdad."""
    if not ruta:
        raise ValueError("falta la ruta")
    r = str(ruta).strip().strip('"\'').replace("\\", "/")
    if not re.match(r"^[a-zA-Z]:/", r) and not (r.startswith("/") and not ES_WINDOWS):
        r = r.strip("/")
    ref = _clave(r)
    if ref in REFERENCIAS:
        ult = _CTX.get("ultimo")
        if "captura" in ref and not (ult and "captura" in _norm(Path(ult).parent.name)):
            ult = ultima_captura() or ult
        if ult:
            return Path(ult)
    conocidas = carpetas_conocidas()
    if base_uni:
        conocidas["uni"] = Path(base_uni)
    if r.startswith("~"):
        p = Path(os.path.expanduser(r))
        partes = []
    elif re.match(r"^[a-zA-Z]:/", r) or r.startswith("/"):
        p = Path(r)
        partes = []
    else:
        trozos = [t for t in r.split("/") if t not in ("", ".")]
        # el alias puede ocupar 1 o 2 trozos ("capturas wiko", "mis documentos" vienen como uno solo normalmente)
        clave = ALIAS.get(_clave(trozos[0])) if trozos else None
        if clave and clave in conocidas:
            p, partes = conocidas[clave], trozos[1:]
            if clave == "uni" and partes and base_uni:
                asig = _carpeta_asignatura(base_uni, partes[0])
                if asig:
                    p, partes = asig, partes[1:]
        else:
            p, partes = conocidas["escritorio"], trozos
        for t in partes:  # carpeta a carpeta, corrigiendo nombres aproximados
            if t == "..":
                p = p.parent
                continue
            exacto = p / t
            if exacto.exists() or not p.is_dir():
                p = exacto
            else:
                p = _hijo_parecido(p, t) or exacto
    p = Path(os.path.normpath(str(p)))
    if not _dentro_de_home(p):
        raise PermissionError("solo trabajo dentro de su carpeta de usuario")
    return p


def _donde_buscar(base_uni):
    k = carpetas_conocidas()
    zonas = [(k["capturas"], 1), (k["escritorio"], 3), (k["descargas"], 2), (k["documentos"], 3), (k["imagenes"], 2),
             (k["videos"], 1), (k["musica"], 1)]
    if base_uni:
        zonas.append((Path(base_uni), 6))
    return zonas


def _recorrer(raiz, prof):
    try:
        for e in os.scandir(raiz):
            if e.name.startswith((".", "~$")) or e.name in ("venv", "node_modules", "__pycache__", "$RECYCLE.BIN"):
                continue
            yield Path(e.path)
            if prof > 1 and e.is_dir(follow_symlinks=False):
                yield from _recorrer(e.path, prof - 1)
    except OSError:
        return


class Ambiguo(Exception):
    def __init__(self, nombre, opciones):
        self.opciones = [str(o) for o in opciones]
        super().__init__(f"hay {len(opciones)} archivos que encajan con «{nombre}»: " +
                         "; ".join(str(o) for o in opciones[:5]) + ". Dígame cuál (ruta completa)")


def localizar(ruta, base_uni=None, buscador=None):
    """Encuentra un archivo/carpeta EXISTENTE aunque la ruta venga mal: primero la resuelve, luego busca el nombre
    en capturas, escritorio, descargas, documentos, imágenes y la carpeta de la uni, y por último en el índice."""
    p = resolver(ruta, base_uni)
    if p.exists():
        return p
    nombre = Path(str(ruta).replace("\\", "/")).name
    k = _clave(nombre)
    kstem = _clave(Path(nombre).stem)
    if not k:
        raise FileNotFoundError(f"no encuentro {p}")
    exactos, por_stem, vistos = [], [], set()
    for raiz, prof in _donde_buscar(base_uni):
        for f in _recorrer(raiz, prof):
            if f in vistos:
                continue
            vistos.add(f)
            if _clave(f.name) == k:
                exactos.append(f)
            elif _clave(f.stem) == kstem:
                por_stem.append(f)
        if len(exactos) == 1:  # en orden de prioridad: si ya está en capturas/escritorio no hace falta seguir
            return exactos[0]
    for grupo in (exactos, por_stem):
        if len(grupo) == 1:
            return grupo[0]
        if len(grupo) > 1:
            grupo.sort(key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True)
            raise Ambiguo(nombre, grupo)
    if buscador is not None:
        try:
            res = buscador.buscar(Path(nombre).stem, None, None, None, None, False, None, 5, "relevancia")
            res = [Path(x["ruta"]) for x in res if Path(x["ruta"]).exists()]
            if len(res) == 1 or (res and _clave(res[0].stem) == kstem):
                return res[0]
        except Exception:
            pass
    raise FileNotFoundError(f"no encuentro «{nombre}» (he mirado capturas, escritorio, descargas, documentos, "
                            f"imágenes y la uni). Dígame la carpeta")


def _reintentar(fn, *args):
    """Windows/OneDrive a veces bloquean un archivo un momento (sincronizando o abierto en un visor): reintenta."""
    ultimo = None
    for espera in (0, 0.3, 0.6, 1.0, 1.5):
        if espera:
            time.sleep(espera)
        try:
            return fn(*args)
        except PermissionError as e:
            ultimo = e
    raise PermissionError("el archivo está abierto o bloqueado por otro programa (un visor, Word, OneDrive...). "
                          "Ciérrelo y lo repito") from ultimo


def _anotar_op(tipo, origen, destino):
    _OPS.append({"tipo": tipo, "origen": str(origen), "destino": str(destino), "ts": time.time()})
    del _OPS[:-20]


def deshacer_ultima():
    """Deshace el último renombrado o movimiento hecho por Wiko."""
    while _OPS:
        op = _OPS.pop()
        o, d = Path(op["origen"]), Path(op["destino"])
        if op["tipo"] == "copiar":
            continue
        if d.exists() and not o.exists():
            o.parent.mkdir(parents=True, exist_ok=True)
            _reintentar(shutil.move, str(d), str(o))
            return {"deshecho": op["tipo"], "vuelve_a": str(o)}
    raise FileNotFoundError("no hay ningún cambio reciente de archivos que deshacer")


# ------------------------------------------------------------------ archivos
def listar(ruta, base_uni=None, maximo=60):
    p = resolver(ruta, base_uni)
    if not p.is_dir():
        try:
            p = localizar(ruta, base_uni)
        except Exception:
            raise FileNotFoundError(f"no existe la carpeta {p}")
        if not p.is_dir():
            raise FileNotFoundError(f"{p.name} es un archivo, no una carpeta")
    items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    return {"carpeta": str(p), "total": len(items),
            "elementos": [(x.name + ("/" if x.is_dir() else "")) for x in items[:maximo]]}


def crear_carpeta(ruta, base_uni=None):
    p = resolver(ruta, base_uni)
    p.mkdir(parents=True, exist_ok=True)
    return {"creada": str(p)}


def crear_archivo(ruta, texto="", base_uni=None):
    p = resolver(ruta, base_uni)
    if p.exists():
        raise FileExistsError(f"ya existe {p.name}; no lo sobrescribo")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto or "", encoding="utf-8")
    return {"creado": str(p)}


def _libre(d):
    """Si d ya existe, devuelve 'nombre (2).ext', 'nombre (3).ext'..."""
    i = 2
    base = d
    while d.exists():
        d = base.with_name(f"{base.stem} ({i}){base.suffix}")
        i += 1
    return d


def _destino(origen, destino, base_uni, numerar=True):
    """Carpeta (existente o nueva) o ruta final. 'escritorio/Prácticas' sin extensión = carpeta, se crea si no existe."""
    d = resolver(destino, base_uni)
    if d.is_dir():
        d = d / origen.name
    elif not d.exists() and (not d.suffix or origen.is_dir() or d.suffix.lower() != origen.suffix.lower()):
        d.mkdir(parents=True, exist_ok=True)  # carpeta nueva: "muévela a una carpeta llamada X"
        d = d / origen.name
    if d.exists():
        if not numerar:
            raise FileExistsError(f"ya existe {d.name} en el destino; no lo sobrescribo")
        d = _libre(d)
    if d.resolve() == origen.resolve():
        raise ValueError("ya está en esa carpeta")
    return d


def copiar(origen, destino, base_uni=None):
    o = localizar(origen, base_uni)
    d = _destino(o, destino, base_uni)
    _reintentar(shutil.copytree if o.is_dir() else shutil.copy2, o, d)
    _anotar_op("copiar", o, d)
    return {"copiado": str(d)}


def mover(origen, destino, base_uni=None):
    o = localizar(origen, base_uni)
    d = _destino(o, destino, base_uni)
    d.parent.mkdir(parents=True, exist_ok=True)
    _reintentar(shutil.move, str(o), str(d))
    _anotar_op("mover", o, d)
    return {"movido": str(d), "desde": str(o)}


TIPOS_ORDEN = {
    "Documentos": {".pdf", ".doc", ".docx", ".odt", ".txt", ".rtf", ".md", ".ppt", ".pptx", ".odp", ".epub"},
    "Hojas de cálculo": {".xls", ".xlsx", ".csv", ".ods", ".sgd", ".sgp"},
    "Imágenes": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg", ".ico"},
    "Vídeos": {".mp4", ".mov", ".mkv", ".avi", ".webm"},
    "Música": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Comprimidos": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Instaladores": {".exe", ".msi", ".msix", ".appx", ".apk", ".iso"},
    "Código": {".py", ".r", ".rmd", ".sql", ".js", ".html", ".css", ".java", ".c", ".cpp", ".json", ".ipynb"},
}


def plan_ordenar(ruta, base_uni=None):
    """Qué archivos irían a cada subcarpeta por tipo (no toca nada). Solo archivos sueltos de esa carpeta, no subcarpetas."""
    p = resolver(ruta, base_uni)
    if not p.is_dir():
        raise FileNotFoundError(f"no existe la carpeta {p}")
    plan = {}
    for f in p.iterdir():
        if not f.is_file() or f.name.startswith(("~$", ".")) or f.suffix.lower() in (".tmp", ".crdownload", ".part", ".ini"):
            continue
        destino = next((k for k, ext in TIPOS_ORDEN.items() if f.suffix.lower() in ext), "Otros")
        plan.setdefault(destino, []).append(f.name)
    return {"carpeta": str(p), "plan": plan, "total": sum(len(v) for v in plan.values())}


def ordenar(carpeta, plan):
    """Mueve según el plan sin sobrescribir nada y guarda un registro para poder deshacerlo."""
    import json as _json

    base = Path(carpeta)
    hechos = []
    for sub, nombres in plan.items():
        (base / sub).mkdir(exist_ok=True)
        for n in nombres:
            o, d = base / n, base / sub / n
            if not o.exists():
                continue
            i = 1
            while d.exists():  # nunca se pisa un archivo: se numera
                d = base / sub / f"{Path(n).stem} ({i}){Path(n).suffix}"
                i += 1
            shutil.move(str(o), str(d))
            hechos.append([str(o), str(d)])
    (base / ".wiko_orden.json").write_text(_json.dumps(hechos, ensure_ascii=False), encoding="utf-8")
    return {"movidos": len(hechos)}


def deshacer_orden(ruta, base_uni=None):
    import json as _json

    base = resolver(ruta, base_uni)
    reg = base / ".wiko_orden.json"
    if not reg.exists():
        raise FileNotFoundError("no hay ninguna ordenación que deshacer en esa carpeta")
    n = 0
    for o, d in _json.loads(reg.read_text(encoding="utf-8")):
        if Path(d).exists() and not Path(o).exists():
            shutil.move(d, o)
            n += 1
    reg.unlink()
    return {"devueltos": n}


def renombrar(ruta, nuevo_nombre, base_uni=None):
    o = localizar(ruta, base_uni)
    nuevo_nombre = str(nuevo_nombre or "").strip().strip('"\'')
    if not nuevo_nombre:
        raise ValueError("falta el nombre nuevo")
    nuevo_nombre = re.sub(r'[\\/:*?"<>|]', "-", nuevo_nombre).rstrip(". ")  # caracteres que Windows no admite
    if o.is_file() and o.suffix and Path(nuevo_nombre).suffix.lower() != o.suffix.lower():
        # conserva la extensión ("prueba 1" o "prueba 1.0" → "prueba 1.png"); solo cambia si dijo una extensión conocida
        suf = Path(nuevo_nombre).suffix.lower()
        if not (suf and len(suf) <= 5 and suf[1:].isalpha() and suf != o.suffix.lower() and suf in _EXT_CONOCIDAS):
            nuevo_nombre += o.suffix
    d = o.with_name(nuevo_nombre)
    if d == o:
        return {"renombrado": str(d), "nota": "ya se llamaba así"}
    if d.exists() and str(d).lower() != str(o).lower():
        raise FileExistsError(f"ya existe {d.name} en esa carpeta; dígame otro nombre")
    _reintentar(o.rename, d)
    _anotar_op("renombrar", o, d)
    return {"renombrado": str(d), "desde": str(o)}


_EXT_CONOCIDAS = {e for s in TIPOS_ORDEN.values() for e in s}


def a_la_papelera(ruta, base_uni=None):
    """Envía a la Papelera de reciclaje (recuperable), nunca borra definitivamente."""
    o = localizar(ruta, base_uni)
    carpetas = {str(v).lower() for v in carpetas_conocidas().values()}
    if str(o).lower() in carpetas:
        raise PermissionError("no envío carpetas principales del sistema a la papelera")
    if not ES_WINDOWS:
        raise OSError("solo disponible en Windows")

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(o) + "\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) != 0 or op.fAnyOperationsAborted:
        raise OSError("Windows no ha podido enviarlo a la papelera")
    return {"a_la_papelera": str(o)}


# ------------------------------------------------------------------ ventanas
def _titulo(h):
    n = user32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, b, n + 1)
    return b.value


def _proceso_de(h):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    try:
        import psutil

        return psutil.Process(pid.value).name().replace(".exe", ""), pid.value
    except Exception:
        return "", pid.value


def ventanas():
    """Ventanas visibles con título: [(hwnd, titulo, proceso)]."""
    if not ES_WINDOWS:
        return []
    res = []
    PROTO = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        if user32.IsWindowVisible(h) and user32.GetWindowTextLengthW(h) > 0 and not user32.GetWindow(h, 4):  # sin dueño
            t = _titulo(h)
            if t not in ("Program Manager", "Configuración", "Settings") and not t.startswith("MSCTFIME"):
                proc, _pid = _proceso_de(h)
                if proc.lower() not in ("textinputhost", "applicationframehost", "shellexperiencehost", "searchhost"):
                    res.append((h, t, proc))
        return True

    user32.EnumWindows(PROTO(cb), 0)
    return res


def ventana_activa():
    if not ES_WINDOWS:
        return ""
    h = user32.GetForegroundWindow()
    proc, _ = _proceso_de(h)
    t = _titulo(h)
    return f"{t} ({proc})" if proc else t


def _buscar_ventana(nombre):
    n = _norm(nombre)
    try:
        from apps import ALIAS

        n = _norm(ALIAS.get(n, n))
    except Exception:
        pass
    mejores = []
    for h, t, p in ventanas():
        tn, pn = _norm(t), _norm(p)
        if n == pn or n in tn or n in pn or all(w in tn + " " + pn for w in n.split()):
            mejores.append((0 if n == pn else 1, h, t))
    if not mejores:
        return None, None
    mejores.sort()
    return mejores[0][1], mejores[0][2]


def accion_ventana(nombre, accion):
    """accion: enfocar | minimizar | maximizar | restaurar | cerrar | minimizar_todo"""
    if not ES_WINDOWS:
        raise OSError("solo disponible en Windows")
    if accion == "minimizar_todo":
        import pyautogui

        pyautogui.hotkey("win", "d")
        return {"ok": True}
    h, t = _buscar_ventana(nombre or "")
    if not h:
        raise LookupError(f"no veo ninguna ventana de {nombre}")
    SW = {"minimizar": 6, "maximizar": 3, "restaurar": 9}
    if accion == "cerrar":
        user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE: como pulsar la X (el programa puede preguntar si guardar)
    elif accion in SW:
        user32.ShowWindow(h, SW[accion])
    if accion in ("enfocar", "maximizar", "restaurar"):
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)
        # truco para que Windows deje traer la ventana delante
        user32.keybd_event(0x12, 0, 0, 0)
        user32.SetForegroundWindow(h)
        user32.keybd_event(0x12, 0, 2, 0)
    return {"ventana": t, "accion": accion}


# ------------------------------------------------------------------ procesos
def procesos(orden="memoria", n=8):
    import psutil

    datos = []
    for p in psutil.process_iter(["name", "memory_info", "cpu_percent"]):
        try:
            datos.append((p.info["name"], p.info["memory_info"].rss, p.info["cpu_percent"] or 0))
        except Exception:
            pass
    agrup = {}
    for nom, mem, cpu in datos:
        a = agrup.setdefault((nom or "?").replace(".exe", ""), [0, 0.0])
        a[0] += mem
        a[1] += cpu
    clave = (lambda kv: kv[1][1]) if orden == "cpu" else (lambda kv: kv[1][0])
    top = sorted(agrup.items(), key=clave, reverse=True)[:n]
    return {"procesos": [{"nombre": k, "ram_mb": round(v[0] / 2**20), "cpu": round(v[1], 1)} for k, v in top],
            "ram_total_uso": f"{psutil.virtual_memory().percent:.0f}%", "cpu_total": f"{psutil.cpu_percent(0.3):.0f}%"}


PROTEGIDOS = {"system", "csrss", "wininit", "winlogon", "lsass", "services", "smss", "svchost", "explorer", "dwm",
              "msmpeng", "securityhealthservice", "python", "pythonw", "registry", "fontdrvhost", "audiodg", "sihost"}


def buscar_procesos(nombre):
    import psutil

    n = _norm(nombre).replace(".exe", "")
    try:
        from apps import ALIAS

        n = _norm(ALIAS.get(n, n))
    except Exception:
        pass
    encontrados = []
    for p in psutil.process_iter(["name", "pid"]):
        nom = _norm(p.info["name"] or "").replace(".exe", "")
        if nom and (nom == n or n.replace(" ", "") in nom.replace(" ", "")):
            encontrados.append(p)
    return encontrados


def terminar_procesos(nombre):
    ps = buscar_procesos(nombre)
    ps = [p for p in ps if _norm(p.info["name"]).replace(".exe", "") not in PROTEGIDOS and p.pid != os.getpid()]
    if not ps:
        raise LookupError(f"no hay ningún proceso de {nombre} que pueda cerrar")
    for p in ps:
        try:
            p.terminate()
        except Exception:
            pass
    return {"cerrados": len(ps), "nombre": ps[0].info["name"]}


def nombres_procesos():
    """Nombres (sin .exe) de todos los procesos del usuario."""
    import psutil

    res = []
    for p in psutil.process_iter(["name"]):
        try:
            res.append((p.info["name"] or "").replace(".exe", ""))
        except Exception:
            pass
    return res


def cerrar_ventanas_de(coincide):
    """Pide cerrarse (como la X, WM_CLOSE) a las ventanas cuyo (proceso, título) cumpla 'coincide'. Devuelve cuántas."""
    n = 0
    for h, titulo, proc in ventanas():
        if _norm(proc) in PROTEGIDOS:
            continue
        if coincide(proc, titulo):
            user32.PostMessageW(h, 0x0010, 0, 0)
            n += 1
    return n


def tecla_multimedia(accion):
    """play_pausa / siguiente / anterior con las teclas multimedia de Windows (sirve aunque falle la API de Spotify)."""
    vk = {"play_pausa": 0xB3, "siguiente": 0xB0, "anterior": 0xB1}[accion]
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


# ------------------------------------------------------------------ volumen y teclas
def volumen_a(nivel):
    """Pone el volumen en 'nivel' (0-100) con las teclas multimedia (cada pulsación = 2 %)."""
    if not ES_WINDOWS:
        raise OSError("solo disponible en Windows")
    nivel = max(0, min(100, int(nivel)))
    for _ in range(50):
        user32.keybd_event(0xAE, 0, 0, 0)
        user32.keybd_event(0xAE, 0, 2, 0)
    for _ in range(round(nivel / 2)):
        user32.keybd_event(0xAF, 0, 0, 0)
        user32.keybd_event(0xAF, 0, 2, 0)
        time.sleep(0.005)
    return {"volumen": nivel}


TECLAS_BLOQUEADAS = [{"ctrl", "alt", "delete"}, {"ctrl", "alt", "supr"}, {"win", "l"}]


def pulsar_teclas(teclas):
    """'ctrl+shift+t', 'alt+tab', 'win+e', 'f5'..."""
    import pyautogui

    trad = {"control": "ctrl", "windows": "win", "supr": "delete", "suprimir": "delete", "intro": "enter",
            "escape": "esc", "espacio": "space", "mayus": "shift", "mayúsculas": "shift", "tabulador": "tab",
            "arriba": "up", "abajo": "down", "izquierda": "left", "derecha": "right", "inicio": "home", "fin": "end",
            "retroceso": "backspace", "borrar": "backspace", "imprpant": "printscreen"}
    partes = [trad.get(_norm(k.strip()), _norm(k.strip())) for k in re.split(r"[+\s]+", teclas) if k.strip()]
    if not partes:
        raise ValueError("no ha dicho qué teclas")
    if set(partes) in TECLAS_BLOQUEADAS:
        raise PermissionError("esa combinación es de seguridad del sistema; púlsela usted")
    pyautogui.hotkey(*partes)
    return {"pulsado": "+".join(partes)}
