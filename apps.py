# -*- coding: utf-8 -*-
"""Índice de los programas instalados (accesos directos del menú Inicio y del escritorio)
para poder abrir cualquiera por su nombre: "abre el lol", "abre valorant", "abre davinci"..."""
import difflib
import json
import os
import subprocess
import threading
import time
import re
import sys
import unicodedata
from pathlib import Path

# formas de llamar a cosas que no coinciden con el nombre del acceso directo
ALIAS = {
    "lol": "league of legends", "el lol": "league of legends", "league": "league of legends", "liga": "league of legends",
    "valo": "valorant", "el valo": "valorant", "tft": "teamfight tactics", "minecraft": "minecraft launcher",
    "gta": "rockstar games launcher", "gta 5": "rockstar games launcher", "gta v": "rockstar games launcher",
    "davinci": "davinci resolve", "visual": "visual studio code", "vscode": "visual studio code", "code": "visual studio code",
    "word": "word", "excel": "excel", "power point": "powerpoint", "obs": "obs studio", "riot": "cliente de riot",
    "epic": "epic games launcher", "postgres": "pgadmin 4", "pgadmin": "pgadmin 4", "r studio": "rstudio",
    "calculadora": "calculadora", "bloc de notas": "bloc de notas", "explorador": "explorador de archivos",
    "configuracion": "configuración", "ajustes": "configuración", "administrador de tareas": "administrador de tareas",
    "whatsapp": "whatsapp", "discord": "discord", "steam": "steam", "chrome": "google chrome", "navegador": "google chrome",
    "edge": "microsoft edge", "blitz": "blitz", "nvidia": "nvidia app", "nitro sense": "nitrosense", "nitrosense": "nitrosense",
}

# protocolos que lanzan directamente (sin acceso directo)
DIRECTOS = {
    "spotify": "spotify:", "configuración": "ms-settings:", "ajustes de sonido": "ms-settings:sound",
    "ajustes de pantalla": "ms-settings:display", "wifi": "ms-settings:network-wifi", "bluetooth": "ms-settings:bluetooth",
    "impresoras": "ms-settings:printers", "actualizaciones": "ms-settings:windowsupdate", "energía": "ms-settings:powersleep",
    "aplicaciones de inicio": "ms-settings:startupapps", "privacidad del micrófono": "ms-settings:privacy-microphone",
    "almacenamiento": "ms-settings:storagesense", "explorador de archivos": "explorer.exe", "calculadora": "calc.exe",
    "bloc de notas": "notepad.exe", "administrador de tareas": "taskmgr.exe", "paint": "mspaint.exe",
}


def _norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


CACHE_INICIO = Path(__file__).resolve().parent / "apps_inicio.json"


def apps_del_menu_inicio():
    """Todas las apps del menú Inicio, también las de la Microsoft Store (Claude, WhatsApp, Spotify de la Store...).
    Devuelve {nombre: AppID}; se abren con explorer.exe shell:AppsFolder\\AppID."""
    if sys.platform != "win32":
        return {}
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                       capture_output=True, text=True, timeout=30, creationflags=0x08000000, encoding="utf-8", errors="ignore")
    datos = json.loads(r.stdout or "[]")
    if isinstance(datos, dict):
        datos = [datos]
    return {d["Name"]: d["AppID"] for d in datos if d.get("Name") and d.get("AppID")}


def abrir_destino(destino):
    """Abre un acceso directo, una URI o una app de la Store."""
    if str(destino).startswith("shell:AppsFolder"):
        subprocess.Popen(["explorer.exe", destino], creationflags=0x08000000 if sys.platform == "win32" else 0)
        return True
    return False


# Juegos de Riot: se lanzan directamente (el cliente de Riot se abre y arranca el juego solo, sin tener que darle a "Jugar")
JUEGOS_RIOT = {"lol": "league_of_legends", "league of legends": "league_of_legends", "league": "league_of_legends",
               "el lol": "league_of_legends", "valorant": "valorant", "legends of runeterra": "bacon", "runeterra": "bacon"}
PROCESO_JUEGO = {"league_of_legends": "leagueclient", "valorant": "valorant", "bacon": "lor"}


def _riot_client():
    """Ruta de RiotClientServices.exe (la que apunta Riot en RiotClientInstalls.json, o la de siempre)."""
    import os

    try:
        cfg = json.loads((Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Riot Games" / "RiotClientInstalls.json")
                         .read_text(encoding="utf-8"))
        for k in ("rc_default", "rc_live", "rc_beta"):
            if cfg.get(k) and Path(cfg[k]).exists():
                return Path(cfg[k])
    except Exception:
        pass
    for p in (r"C:\Riot Games\Riot Client\RiotClientServices.exe", r"D:\Riot Games\Riot Client\RiotClientServices.exe"):
        if Path(p).exists():
            return Path(p)
    return None


def _proceso_activo(fragmento):
    try:
        import psutil

        return any(fragmento in (p.info["name"] or "").lower() for p in psutil.process_iter(["name"]))
    except Exception:
        return False


def _pulsar_jugar_riot(espera=25):
    """Si el juego no ha arrancado solo, pulsa el botón Jugar/Play del cliente de Riot (accesibilidad de Windows)."""
    try:
        import uiautomation as auto
    except Exception:
        return False
    fin = time.time() + espera
    with auto.UIAutomationInitializerInThread(debug=False):
        while time.time() < fin:
            win = auto.WindowControl(searchDepth=1, RegexName="(?i)riot client.*")
            if win.Exists(1):
                for nombre in ("Jugar", "JUGAR", "Play", "PLAY"):
                    b = win.ButtonControl(searchDepth=40, Name=nombre)
                    if b.Exists(0.5):
                        try:
                            b.Click(simulateMove=False)
                            return True
                        except Exception:
                            pass
            time.sleep(1.5)
    return False


def abrir_juego_riot(texto, al_fallar=None):
    """Lanza LoL/Valorant directamente. Devuelve el nombre del juego si lo ha manejado, o None si no es un juego de Riot."""
    import re as _re

    t = _norm(texto)
    producto = next((v for k, v in sorted(JUEGOS_RIOT.items(), key=lambda x: -len(x[0])) if _re.search(rf"\b{_re.escape(k)}\b", t)), None)
    if not producto:
        return None
    exe = _riot_client()
    if not exe:
        return None  # sin cliente de Riot localizado: se abre el acceso directo normal
    subprocess.Popen([str(exe), f"--launch-product={producto}", "--launch-patchline=live"],
                     creationflags=0x08000000 if sys.platform == "win32" else 0)

    def comprobar():
        # si a los ~20 s el juego no ha arrancado (p. ej. el cliente se queda en su página), se pulsa Jugar
        for _ in range(20):
            time.sleep(1)
            if _proceso_activo(PROCESO_JUEGO[producto]):
                return
        if not _pulsar_jugar_riot() and al_fallar:
            al_fallar()

    threading.Thread(target=comprobar, daemon=True).start()
    return producto


class Apps:
    def __init__(self):
        self.indice = {}  # nombre normalizado -> ruta del acceso directo o shell:AppsFolder\AppID
        self.ultima_inicio = 0.0
        self.cargar()
        threading.Thread(target=self.cargar_inicio, daemon=True).start()  # la lista de la Store, sin retrasar el arranque

    def cargar_inicio(self, forzar=False):
        """Añade las apps del menú Inicio (Store incluidas). Se guarda en caché y se renueva una vez al día."""
        datos = None
        try:
            if not forzar and CACHE_INICIO.exists() and time.time() - CACHE_INICIO.stat().st_mtime < 86400:
                datos = json.loads(CACHE_INICIO.read_text(encoding="utf-8"))
        except Exception:
            datos = None
        if datos is None:
            try:
                datos = apps_del_menu_inicio()
                CACHE_INICIO.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
            except Exception:
                datos = {}
        self.ultima_inicio = time.time()
        nuevo = dict(self.indice)  # se sustituye entero: nunca se cambia mientras otro hilo lo recorre
        for nombre, appid in datos.items():
            n = _norm(nombre)
            if n and not re.search(r"\b(uninstall|desinstalar|readme|help|ayuda)\b", n):
                nuevo.setdefault(n, "shell:AppsFolder\\" + appid)
        self.indice = nuevo
        return len(datos)

    def carpetas(self):
        h = Path.home()
        prog = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
        return [prog / "Microsoft/Windows/Start Menu/Programs",
                Path(os.environ.get("APPDATA", h / "AppData/Roaming")) / "Microsoft/Windows/Start Menu/Programs",
                h / "OneDrive/Desktop", h / "Desktop", Path(r"C:\Users\Public\Desktop")]

    def cargar(self):
        self.indice.clear()
        for raiz in self.carpetas():
            if not raiz.is_dir():
                continue
            for dp, _, fns in os.walk(raiz):
                for fn in fns:
                    if not fn.lower().endswith((".lnk", ".url", ".appref-ms")):
                        continue
                    nombre = _norm(Path(fn).stem)
                    if re.search(r"\b(uninstall|desinstalar|readme|help|ayuda|documentation|release notes|website)\b", nombre):
                        continue
                    self.indice.setdefault(nombre, str(Path(dp) / fn))
        return len(self.indice)

    def buscar(self, pedido):
        """Devuelve (nombre, destino) del programa que mejor encaja, o (None, None)."""
        q = _norm(pedido)
        q = re.sub(r"^(el|la|los|las|al|a)\s+", "", q)
        q = ALIAS.get(q, q)
        if q in DIRECTOS and q not in self.indice:
            return q, DIRECTOS[q]
        if q in self.indice:
            return q, self.indice[q]
        # empieza por / contiene
        empieza = [n for n in self.indice if n.startswith(q)]
        if empieza:
            n = min(empieza, key=len)
            return n, self.indice[n]
        contiene = [n for n in self.indice if re.search(rf"\b{re.escape(q)}\b", n)]
        if contiene:
            n = min(contiene, key=len)
            return n, self.indice[n]
        parecido = difflib.get_close_matches(q, list(self.indice) + list(DIRECTOS), n=1, cutoff=0.72)
        if parecido:
            n = parecido[0]
            return n, self.indice.get(n) or DIRECTOS.get(n)
        return None, None

    def lista(self, maximo=80):
        """Nombres de programas para dárselos al cerebro."""
        utiles = sorted(n for n in self.indice if len(n) < 40)
        return utiles[:maximo]


if __name__ == "__main__":
    a = Apps()
    print(len(a.indice), "programas")
    for q in sys.argv[1:]:
        print(q, "->", a.buscar(q))
