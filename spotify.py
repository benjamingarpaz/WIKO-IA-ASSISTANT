# -*- coding: utf-8 -*-
"""Control de Spotify para Wiko (API oficial, requiere Spotify Premium y una app de desarrollador propia).
Inicio de sesión con PKCE: no hace falta secreto, solo el Client ID."""
import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOKEN = BASE / "spotify_token.json"
REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = ("user-modify-playback-state user-read-playback-state user-read-currently-playing playlist-read-private "
          "user-library-read user-library-modify playlist-modify-public playlist-modify-private")
DJ = "spotify:playlist:37i9dQZF1EYkqdzj48dyYq"


class Spotify:
    def __init__(self, client_id):
        self.client_id = (client_id or "").strip()
        self.tok = None
        try:
            self.tok = json.loads(TOKEN.read_text(encoding="utf-8"))
        except Exception:
            pass

    @property
    def configurado(self):
        return bool(self.client_id)

    @property
    def conectado(self):
        return bool(self.tok and self.tok.get("refresh_token"))

    # ------------------------------------------------------------ inicio de sesión
    def conectar(self, timeout=180):
        import requests

        verificador = secrets.token_urlsafe(64)[:96]
        reto = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
        estado = secrets.token_urlsafe(16)
        url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES,
            "code_challenge_method": "S256", "code_challenge": reto, "state": estado})
        recibido = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if q.get("state", [""])[0] == estado:
                    recibido.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                ok = "code" in recibido
                self.wfile.write(("<h2 style='font-family:sans-serif'>" + ("Spotify conectado con Wiko. Ya puedes cerrar esta pestaña."
                                  if ok else "No se pudo conectar. Vuelve a intentarlo.") + "</h2>").encode())

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 8888), H)
        srv.timeout = 1
        webbrowser.open(url)
        fin = time.time() + timeout
        while time.time() < fin and not recibido:
            srv.handle_request()
        srv.server_close()
        if "code" not in recibido:
            raise RuntimeError(recibido.get("error", "no se completó el inicio de sesión"))
        r = requests.post("https://accounts.spotify.com/api/token", timeout=15, data={
            "grant_type": "authorization_code", "code": recibido["code"], "redirect_uri": REDIRECT,
            "client_id": self.client_id, "code_verifier": verificador})
        r.raise_for_status()
        self._guardar(r.json())

    def _guardar(self, d):
        if self.tok and "refresh_token" not in d:
            d["refresh_token"] = self.tok.get("refresh_token")
        d["expira"] = time.time() + int(d.get("expires_in", 3600)) - 60
        self.tok = d
        TOKEN.write_text(json.dumps(d), encoding="utf-8")

    def _token(self):
        import requests

        if not self.conectado:
            raise RuntimeError("no conectado")
        if time.time() > self.tok.get("expira", 0):
            r = requests.post("https://accounts.spotify.com/api/token", timeout=15, data={
                "grant_type": "refresh_token", "refresh_token": self.tok["refresh_token"], "client_id": self.client_id})
            r.raise_for_status()
            self._guardar(r.json())
        return self.tok["access_token"]

    def api(self, metodo, ruta, **kw):
        import requests

        r = requests.request(metodo, "https://api.spotify.com/v1" + ruta, timeout=15,
                             headers={"Authorization": f"Bearer {self._token()}"}, **kw)
        if r.status_code == 204 or not r.content.strip():
            return {}
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message", r.text)
            except Exception:
                msg = r.text
            raise RuntimeError(f"Spotify {r.status_code}: {msg}")
        try:
            return r.json()
        except ValueError:
            return {}

    @property
    def permisos_nuevos(self):
        """True si la conexión guardada ya incluye los permisos de guardar canciones y playlists."""
        return bool(self.tok) and "user-library-modify" in (self.tok.get("scope") or "")

    # ------------------------------------------------------------ reproducción
    def dispositivo(self, abrir_app):
        """Devuelve el id de un dispositivo donde sonar; si no hay ninguno abre la app de Spotify y espera."""
        for intento in range(12):
            devs = self.api("GET", "/me/player/devices").get("devices", [])
            if devs:
                activo = next((d for d in devs if d.get("is_active")), None)
                pc = next((d for d in devs if d.get("type") == "Computer"), None)
                return (activo or pc or devs[0])["id"]
            if intento == 0:
                abrir_app("spotify:")
            time.sleep(1.5)
        raise RuntimeError("Spotify no aparece abierto")

    def reproducir(self, abrir_app, uris=None, contexto=None):
        dev = self.dispositivo(abrir_app)
        cuerpo = {}
        if uris:
            cuerpo["uris"] = uris
        if contexto:
            cuerpo["context_uri"] = contexto
        try:
            self.api("PUT", f"/me/player/play?device_id={dev}", json=cuerpo or None)
        except RuntimeError as e:
            # sin reproducción activa: primero "despierto" el dispositivo y repito
            if "404" in str(e) or "NO_ACTIVE_DEVICE" in str(e) or "Device not found" in str(e):
                self.api("PUT", "/me/player", json={"device_ids": [dev], "play": False})
                time.sleep(0.8)
                self.api("PUT", f"/me/player/play?device_id={dev}", json=cuerpo or None)
            else:
                raise

    def _suena_dj(self):
        try:
            est = self.api("GET", "/me/player")
            return bool(est.get("is_playing")) and DJ.split(":")[-1] in str((est.get("context") or {}).get("uri", ""))
        except Exception:
            return False

    def poner_dj(self, abrir_app):
        """El DJ: por la API con su lista y COMPROBANDO que suena; si no, se abre en la app y se pulsa su botón."""
        try:
            self.reproducir(abrir_app, contexto=DJ)
            time.sleep(2.5)
            if self._suena_dj():
                return True
        except Exception:
            pass
        abrir_app(DJ)
        time.sleep(4)
        if _pulsar_play_spotify() and (time.sleep(2.5) or self._suena_dj()):
            return True
        return False  # abierto en la app: el usuario solo tiene que darle al play

    def volumen(self, porcentaje):
        self.api("PUT", f"/me/player/volume?volume_percent={max(0, min(100, int(porcentaje)))}")

    def buscar(self, q, tipo, limite=5):
        return self.api("GET", "/search", params={"q": q, "type": tipo, "limit": limite})

    def mis_playlists(self):
        return [p for p in self.api("GET", "/me/playlists", params={"limit": 50}).get("items", []) if p]

    # ---------------------------------------------------------------- búsquedas que aciertan
    def mi_playlist(self, nombre):
        """Una playlist TUYA cuyo nombre se parezca de verdad (las de solo emojis no coinciden con todo)."""
        q = _clave(nombre)
        if not q:
            return None
        mejor, pm = None, 0.0
        for p in self.mis_playlists():
            n = _clave(p.get("name", ""))
            if not n:
                continue  # p. ej. una lista llamada "😗": sin letras no puede coincidir con nada
            r = 1.0 if n == q else _parecido(n, q)
            if r > pm:
                mejor, pm = p, r
        return mejor if pm >= 0.8 else None

    def playlist_publica(self, nombre):
        """Playlist pública cuyo nombre encaje bien (si no, None: mejor elegir canciones que poner cualquier lista)."""
        res = [p for p in self.buscar(nombre, "playlist", 10).get("playlists", {}).get("items", []) if p]
        q = _clave(nombre)
        puntuadas = sorted(((_parecido(_clave(p["name"]), q) + (0.15 if q in _clave(p["name"]) else 0), p) for p in res),
                           key=lambda x: -x[0])
        return puntuadas[0][1] if puntuadas and puntuadas[0][0] >= 0.7 else None

    def artista(self, nombre):
        """El artista que se llama así (no el más popular que se le parezca)."""
        res = [a for a in self.buscar(nombre, "artist", 8).get("artists", {}).get("items", []) if a]
        q = _clave(nombre)
        exactos = [a for a in res if _clave(a["name"]) == q]
        if exactos:
            return max(exactos, key=lambda a: a.get("popularity", 0))
        puntuados = sorted(((_parecido(_clave(a["name"]), q), a) for a in res), key=lambda x: -x[0])
        return puntuados[0][1] if puntuados and puntuados[0][0] >= 0.75 else None

    def canciones_de(self, artista, n=10):
        """Canciones de un artista (búsqueda filtrada por artista; la API no deja pedir su 'top' a esta app)."""
        res = self.buscar(f'artist:"{artista["name"]}"', "track", 10).get("tracks", {}).get("items", [])
        return [t["uri"] for t in res if t and any(x["id"] == artista["id"] for x in t["artists"])][:n]

    def cancion(self, titulo, artista=""):
        """URI de una canción concreta, comprobando que el artista coincide."""
        if not artista:
            # "malibu lucho rk": título y artista mezclados -> la que cubra más palabras de lo pedido
            pal = set(_clave(titulo).split())
            res = [t for t in self.buscar(titulo, "track", 10).get("tracks", {}).get("items", []) if t]
            mejor, pm = None, 0.0
            for i, t in enumerate(res):
                txt = set(_clave(t["name"] + " " + " ".join(x["name"] for x in t["artists"])).split())
                cubre = len(pal & txt) / max(1, len(pal)) - i * 0.01
                if cubre > pm:
                    mejor, pm = t, cubre
            return mejor if pm >= 0.6 else None
        consultas = [f'track:"{titulo}" artist:"{artista}"', f"{titulo} {artista}"]
        for q in consultas:
            res = [t for t in self.buscar(q, "track", 5).get("tracks", {}).get("items", []) if t]
            for t in res:
                ok_titulo = _parecido(_clave(t["name"]).split(" feat")[0], _clave(titulo)) >= 0.6 or _clave(titulo) in _clave(t["name"])
                ok_artista = not artista or any(_parecido(_clave(x["name"]), _clave(artista)) >= 0.7 or _clave(artista) in _clave(x["name"])
                                                for x in t["artists"])
                if ok_titulo and ok_artista:
                    return t
        return None

    def canciones_por_busqueda(self, descripcion, n=30):
        """Plan B sin IA: canciones de Spotify que encajen con las palabras (género, década...)."""
        d = _clave(descripcion)
        generos = {"reggaeton": "reggaeton", "regueton": "reggaeton", "reguetón": "reggaeton", "trap": "trap latino", "techno": "techno",
                   "tecno": "techno", "rock": "rock", "pop": "pop", "flamenco": "flamenco", "rap": "rap", "indie": "indie",
                   "electronica": "edm", "salsa": "salsa", "bachata": "bachata", "jazz": "jazz", "clasica": "classical"}
        consultas = []
        dec = re.search(r"(?:anos |los )?(\d0)s?\b", d)
        anio = {"50": "1950-1959", "60": "1960-1969", "70": "1970-1979", "80": "1980-1989", "90": "1990-1999",
                "00": "2000-2009"}.get(dec.group(1)) if dec else None
        gen = next((v for k, v in generos.items() if k in d), None) or ("spanish pop" if "espan" in d else None)
        filtro = " ".join(x for x in [f'genre:"{gen}"' if gen else "", f"year:{anio}" if anio else ""] if x)
        if filtro:
            consultas.append(filtro)
        consultas.append(descripcion)
        vistos, pistas = set(), []
        for q in consultas:
            for pagina in range(3):
                try:
                    res = self.buscar(q, "track", 10) if pagina == 0 else self.api("GET", "/search", params={
                        "q": q, "type": "track", "limit": 10, "offset": pagina * 10})
                except Exception:
                    break
                for t in res.get("tracks", {}).get("items", []):
                    if t and t["uri"] not in vistos:
                        vistos.add(t["uri"])
                        pistas.append(t)
            if len(pistas) >= n:
                break
        nombres, unicas = set(), []
        for t in sorted(pistas, key=lambda t: -t.get("popularity", 0)):  # las más conocidas primero, sin repetir título
            k = _clave(t["name"]).split(" remix")[0]
            if k not in nombres:
                nombres.add(k)
                unicas.append(t)
        return unicas[:n]

    def lista_de_canciones(self, pares, max_hilos=6):
        """[(titulo, artista)] -> pistas encontradas en Spotify, en paralelo y sin repetir."""
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=max_hilos) as ex:
            res = list(ex.map(lambda p: self.cancion(*p), pares))
        vistos, pistas = set(), []
        for t in res:
            if t and t["uri"] not in vistos:
                vistos.add(t["uri"])
                pistas.append(t)
        return pistas

    def sonando(self):
        d = self.api("GET", "/me/player/currently-playing")
        it = d.get("item") if d else None
        if not it:
            return None
        return it["name"], ", ".join(a["name"] for a in it.get("artists", []))

    def control(self, accion):
        rutas = {"pausa": ("PUT", "/me/player/pause"), "sigue": ("PUT", "/me/player/play"),
                 "siguiente": ("POST", "/me/player/next"), "anterior": ("POST", "/me/player/previous")}
        m, r = rutas[accion]
        try:
            self.api(m, r)
        except RuntimeError as e:
            if "Restriction violated" in str(e) and accion in ("sigue", "pausa"):
                return  # ya estaba sonando / ya estaba en pausa
            if "404" in str(e) or "NO_ACTIVE_DEVICE" in str(e):
                devs = self.api("GET", "/me/player/devices").get("devices", [])
                if devs:
                    self.api("PUT", "/me/player", json={"device_ids": [devs[0]["id"]], "play": accion == "sigue"})
                    if accion != "sigue":
                        self.api(m, r)
                    return
            raise

    # ------------------------------------------------------------ biblioteca y playlists
    def actual(self):
        d = self.api("GET", "/me/player/currently-playing")
        it = d.get("item") if d else None
        return it

    def me_gusta(self, uri=None):
        if not uri:
            it = self.actual()
            if not it:
                raise RuntimeError("no suena nada")
            uri = it["uri"]
        self.api("PUT", "/me/library", params={"uris": uri})
        return uri

    def ya_me_gusta(self, uri):
        try:
            r = self.api("GET", "/me/library/contains", params={"uris": uri})
            return bool(r and r[0]) if isinstance(r, list) else False
        except Exception:
            return False

    def añadir_a_playlist(self, nombre_lista, uri=None, crear=True):
        from difflib import get_close_matches

        if not uri:
            it = self.actual()
            if not it:
                raise RuntimeError("no suena nada")
            uri = it["uri"]
        listas = self.mis_playlists()
        nombres = {p["name"].lower(): p for p in listas}
        q = nombre_lista.lower().strip()
        elegida = nombres.get(q) or next((p for n, p in nombres.items() if q in n or n in q), None)
        if not elegida:
            parecido = get_close_matches(q, list(nombres), n=1, cutoff=0.6)
            elegida = nombres[parecido[0]] if parecido else None
        creada = False
        if not elegida and crear:
            elegida = self.api("POST", "/me/playlists", json={"name": nombre_lista.strip().capitalize(), "public": False,
                                                              "description": "Creada por Wiko"})
            creada = True
        if not elegida:
            raise RuntimeError("no encuentro esa playlist")
        self.api("POST", f"/playlists/{elegida['id']}/items", json={"uris": [uri]})
        return elegida["name"], creada


def _pulsar_play_spotify():
    """En la app de escritorio de Spotify, pulsa el botón grande de reproducir de la página abierta (p. ej. la del DJ)."""
    try:
        import uiautomation as auto

        win = auto.WindowControl(searchDepth=1, RegexName=".*Spotify.*")
        if not win.Exists(3):
            return False
        win.SetFocus()
        for nombre in ("Reproducir", "Play", "Reproducir DJ", "Play DJ"):
            b = win.ButtonControl(searchDepth=40, Name=nombre)
            if b.Exists(1):
                b.Click(simulateMove=False)
                return True
    except Exception:
        return False
    return False


def _clave(s):
    """Texto comparable: minúsculas, sin tildes ni emojis ni signos."""
    import unicodedata

    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9ñ ]", " ", s)).strip()


def _parecido(a, b):
    import difflib

    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _sin_tildes(s):
    import unicodedata

    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def interpretar(pedido):
    """'la cancion monaco de bad bunny' -> ('track', 'monaco bad bunny');  'bad bunny' -> ('artist', ...);
    'mi playlist gym' -> ('playlist', 'gym'); 'el dj' -> ('dj', '')"""
    p = re.sub(r"\b(en spotify|por favor|porfa|en el ordenador)\b", "", pedido).strip()
    p = re.sub(r"^(algo de|musica de|canciones de|a)\s+", "artista ", p)
    if re.fullmatch(r"(el |al )?(dj|di jei|deejay|yi yei|dee jay)( de spotify)?", p):
        return "dj", ""
    if re.fullmatch(r"(spotify|musica|la musica|algo de musica|algo)", p):
        return "seguir", ""
    m = re.match(r"^(?:mi |la )?(?:playlist|lista|lista de reproduccion)(?: de)? (.+)", p)
    if m:
        return "playlist", m.group(1)
    m = re.match(r"^(?:el )?(?:album|disco)(?: de)? (.+)", p)
    if m:
        return "album", m.group(1)
    m = re.match(r"^artista (.+)", p)
    if m:
        return "artist", m.group(1)
    m = re.match(r"^(?:la )?(?:cancion|tema|canción)(?: de)? (.+)", p)
    if m:
        return "track", re.sub(r"\bde\b", " ", m.group(1))
    if re.search(r"\bde\b", p):  # "monaco de bad bunny"
        return "track", re.sub(r"\bde\b", " ", p)
    return "auto", p
