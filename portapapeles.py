# -*- coding: utf-8 -*-
"""Portapapeles inteligente de Wiko.

Detecta lo que copias mirando cada segundo el número de secuencia del portapapeles (una llamada a Windows;
~0 % de CPU en reposo). Guarda un historial limitado con categorías,
favoritos y sin duplicados.

Privacidad: no guarda lo que los gestores de contraseñas marcan como privado, ni lo que parezca una contraseña,
tarjeta, IBAN, DNI, clave de API o token; ignora las apps excluidas; se puede vaciar y apagar."""
import json
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ARCHIVO = Path(__file__).resolve().parent / "portapapeles.json"
EXCLUIDAS = ["keepass", "keepassxc", "1password", "bitwarden", "lastpass", "dashlane", "nordpass", "enpass", "proton pass",
             "authenticator", "banco", "bbva", "santander", "caixabank", "ing"]


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


# ---------------------------------------------------------------- clasificación y datos sensibles
def _luhn(num):
    d = [int(c) for c in num][::-1]
    return sum(d[0::2] + [sum(divmod(2 * x, 10)) for x in d[1::2]]) % 10 == 0


def sensible(texto):
    """Devuelve el motivo si parece un dato sensible (no se guarda), o None."""
    t = texto.strip()
    sin_esp = re.sub(r"[\s-]", "", t)
    if re.fullmatch(r"\d{13,19}", sin_esp) and _luhn(sin_esp):
        return "tarjeta"
    if re.search(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){4,7}\b", t.upper()) and t.upper().startswith(("ES", "FR", "DE", "PT", "IT", "GB")):
        return "IBAN"
    if re.fullmatch(r"[XYZ]?\d{7,8}[A-Z]", sin_esp.upper()):
        return "DNI/NIE"
    if re.search(r"(sk-|ghp_|github_pat_|xox[bap]-|AKIA|AIza|AQ\.|eyJ[a-zA-Z0-9_-]{10,}\.)", t):
        return "clave o token"
    if re.search(r"(contraseña|password|passwd|pwd)\s*[:=]", t, re.I):
        return "contraseña"
    # una sola "palabra" de 8-64 caracteres que mezcla mayúsculas, minúsculas, números y símbolos: parece contraseña
    if " " not in t and 8 <= len(t) <= 64 and not t.startswith(("http", "www.")) and "@" not in t:
        clases = sum(bool(re.search(p, t)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]"))
        if clases >= 4 or (clases == 3 and len(t) >= 20 and not re.search(r"[aeiou]{2}", t.lower())):
            return "contraseña"
    return None


def categoria(texto):
    t = texto.strip()
    if re.fullmatch(r"(https?://|www\.)\S+", t):
        return "enlace"
    if re.fullmatch(r"[\w.+-]+@[\w-]+\.[\w.]+", t):
        return "correo"
    if re.fullmatch(r"[+\d\s()-]{9,16}", t) and sum(c.isdigit() for c in t) >= 9:
        return "teléfono"
    lineas = t.splitlines()
    simbolos = len(re.findall(r"[{}();=<>\[\]]|\b(def|class|import|return|public|static|void|SELECT|FROM|WHERE|function|const|let|var|if|for)\b", t))
    if (len(lineas) >= 2 and simbolos >= 3) or (simbolos >= 4 and len(t) < 400):
        return "código"
    if re.fullmatch(r"[A-Za-z]:\\.*|/.+|\\\\.+", t) and "\n" not in t:
        return "ruta"
    if re.fullmatch(r"-?\d+(?:[.,]\d+)?", t):
        return "número"
    return "texto"


# ---------------------------------------------------------------- Windows: leer y escribir texto
_DLLS = None


def _dlls():
    """user32/kernel32 propios con tipos de 64 bits correctos (sin compartir prototipos con otros módulos)."""
    global _DLLS
    if _DLLS is None:
        import ctypes
        from ctypes import wintypes

        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        u.OpenClipboard.argtypes = [wintypes.HWND]
        u.OpenClipboard.restype = wintypes.BOOL
        u.CloseClipboard.restype = wintypes.BOOL
        u.GetClipboardData.argtypes = [wintypes.UINT]
        u.GetClipboardData.restype = wintypes.HANDLE
        u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        u.IsClipboardFormatAvailable.restype = wintypes.BOOL
        u.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        u.RegisterClipboardFormatW.restype = wintypes.UINT
        u.GetClipboardSequenceNumber.restype = wintypes.DWORD
        k.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k.GlobalUnlock.restype = wintypes.BOOL
        _DLLS = (u, k)
    return _DLLS


def leer_texto():
    if sys.platform != "win32":
        return None
    u, k = _dlls()
    for _ in range(5):
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return None
    try:
        # los gestores de contraseñas piden que no se guarde: se respeta
        for fmt in ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore"):
            f = u.RegisterClipboardFormatW(fmt)
            if f and u.IsClipboardFormatAvailable(f):
                return None
        f = u.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
        if f and u.IsClipboardFormatAvailable(f):
            h = u.GetClipboardData(f)
            p = k.GlobalLock(h) if h else None
            if p:
                import ctypes

                valor = ctypes.c_uint32.from_address(p).value
                k.GlobalUnlock(h)
                if valor == 0:
                    return None
        if not u.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
            return None
        h = u.GetClipboardData(13)
        if not h:
            return None
        p = k.GlobalLock(h)
        try:
            import ctypes

            return ctypes.wstring_at(p) if p else None
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def escribir_texto(texto):
    import subprocess

    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"], input=texto, text=True,
                   creationflags=0x08000000, timeout=10)


class Portapapeles:
    def __init__(self, cfg, guardar_config=None):
        self.cfg = cfg
        self.guardar_config = guardar_config
        self.items = []
        self.lock = threading.Lock()
        self.hilo = None
        self.hwnd = None
        self.ignorar_hasta = 0.0
        self.descartados = 0
        self.ultimo_motivo = None
        try:
            self.items = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        except Exception:
            self.items = []

    @property
    def maximo(self):
        return int(self.cfg.get("portapapeles_maximo", 150))

    def excluidas(self):
        return [x.lower() for x in self.cfg.get("portapapeles_excluir", EXCLUIDAS)]

    def _guardar(self):
        with self.lock:
            ARCHIVO.write_text(json.dumps(self.items[-self.maximo:], ensure_ascii=False, indent=0), encoding="utf-8")

    # ---------------------------------------------------------------- recepción
    def nuevo(self, texto, origen=""):
        if not texto or not texto.strip() or time.time() < self.ignorar_hasta:
            return None
        texto = texto[:20000]
        if any(x in origen.lower() for x in self.excluidas()):
            self.descartados += 1
            self.ultimo_motivo = f"app excluida ({origen})"
            return None
        motivo = sensible(texto)
        if motivo:
            self.descartados += 1
            self.ultimo_motivo = motivo
            return None
        with self.lock:
            for i, it in enumerate(self.items):  # duplicado: se sube arriba en vez de repetirlo
                if it["texto"] == texto:
                    it["fecha"] = datetime.now().isoformat(timespec="seconds")
                    it["veces"] = it.get("veces", 1) + 1
                    self.items.append(self.items.pop(i))
                    break
            else:
                self.items.append({"id": int(time.time() * 1000), "texto": texto, "categoria": categoria(texto),
                                   "origen": origen[:60], "fecha": datetime.now().isoformat(timespec="seconds"), "favorito": False})
            # se recortan los más antiguos, pero nunca los favoritos
            sobran = len(self.items) - self.maximo
            if sobran > 0:
                quitar = [x for x in self.items if not x.get("favorito")][:sobran]
                self.items = [x for x in self.items if x not in quitar]
        self._guardar()
        return self.items[-1]

    # ---------------------------------------------------------------- escucha por eventos
    def iniciar(self):
        if sys.platform != "win32" or (self.hilo and self.hilo.is_alive()):
            return
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="portapapeles")
        self.hilo.start()

    def detener(self):
        self._parar = True

    def _bucle(self):
        """Mira cada segundo el número de secuencia del portapapeles (una llamada de Windows, ~0 % de CPU).
        Sin ventanas ocultas ni callbacks: la versión anterior provocaba 'access violation' al arrancar."""
        self._parar = False
        try:
            u, _ = _dlls()
            ultimo = u.GetClipboardSequenceNumber()
        except Exception as e:
            _log(f"portapapeles: no he podido escuchar el portapapeles ({e})")
            return
        time.sleep(3)  # deja terminar el arranque antes de nada
        while not self._parar:
            time.sleep(1)
            try:
                actual = u.GetClipboardSequenceNumber()
                if actual == ultimo:
                    continue
                ultimo = actual
                try:
                    from sistema_win import ventana_activa

                    origen = ventana_activa()
                except Exception:
                    origen = ""
                self.nuevo(leer_texto() or "", origen)
            except Exception as e:
                _log(f"portapapeles: {e}")

    # ---------------------------------------------------------------- consultas
    def buscar(self, texto="", categoria_=None, desde_horas=None, favoritos=False, maximo=15):
        palabras = [w for w in re.findall(r"\w+", texto.lower()) if len(w) > 1]
        limite = None
        if desde_horas:
            limite = datetime.now().timestamp() - float(desde_horas) * 3600
        res = []
        for it in reversed(self.items):
            if categoria_ and it["categoria"] != categoria_:
                continue
            if favoritos and not it.get("favorito"):
                continue
            if limite and datetime.fromisoformat(it["fecha"]).timestamp() < limite:
                continue
            if palabras and not all(w in it["texto"].lower() for w in palabras):
                continue
            res.append(it)
            if len(res) >= maximo:
                break
        return res

    def obtener(self, id_):
        return next((x for x in self.items if x["id"] == int(id_)), None)

    def recuperar(self, id_):
        """Vuelve a poner un elemento en el portapapeles (sin que se duplique en el historial)."""
        it = self.obtener(id_)
        if not it:
            raise LookupError("no encuentro ese elemento")
        self.ignorar_hasta = time.time() + 2
        escribir_texto(it["texto"])
        return it

    def favorito(self, id_, valor=True):
        it = self.obtener(id_)
        if it:
            it["favorito"] = bool(valor)
            self._guardar()
        return it

    def borrar(self, id_=None):
        with self.lock:
            if id_ is None:
                self.items = []  # borrar todo es borrar todo (favoritos incluidos)
            else:
                self.items = [x for x in self.items if x["id"] != int(id_)]
        self._guardar()

    def resumen_categorias(self):
        c = {}
        for it in self.items:
            c[it["categoria"]] = c.get(it["categoria"], 0) + 1
        return c

    @staticmethod
    def vista(it, n=140):
        t = it["texto"].strip().replace("\r", "")
        return t if len(t) <= n else t[:n] + "…"
