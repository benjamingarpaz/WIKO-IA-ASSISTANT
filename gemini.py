# -*- coding: utf-8 -*-
"""Cliente mínimo de la API de Gemini por REST (con claves de reserva si se agota el cupo)."""

import re
import threading

API = "https://generativelanguage.googleapis.com/v1beta"


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


class Gemini:
    """Cliente mínimo de la API de Gemini por REST."""

    def __init__(self, clave, cfg):
        self.clave = (clave or "").strip()
        self._lock = threading.RLock()
        self.cfg = cfg
        self.sin_thinking = set()
        self._modelos = None
        self.agotados = {}  # modelo -> hasta cuándo está sin cupo
        self.retirados = set()  # modelos que Google ha quitado (404): no se vuelven a pedir
        self.reservas = []  # claves de reserva: si una agota el cupo gratis (429), se pasa a la siguiente
        try:
            import secretos

            for k in ("gemini_api_key_2", "gemini_api_key_3"):
                if secretos.tiene(k):
                    self.reservas.append(secretos.obtener(k))
        except Exception:
            pass

    def _rotar(self):
        """Cambia a la siguiente clave (la agotada pasa al final). True si había otra."""
        with self._lock:
            if not self.reservas:
                return False
            self.reservas.append(self.clave)
            self.clave = self.reservas.pop(0)
            self.agotados = {}  # otra cuenta: otro cupo
            self._modelos = None  # cada clave puede tener acceso/cupos distintos
        _log("cupo de Gemini agotado en esta clave: paso a la de reserva")
        return True

    @property
    def listo(self):
        return bool(self.clave)

    def modelos(self):
        # Evita peticiones duplicadas y lecturas parciales de la caché.
        with self._lock:
            if self._modelos is None:
                import requests

                try:
                    clave = self.clave
                    r = requests.get(f"{API}/models", headers={"x-goog-api-key": clave}, params={"pageSize": 200}, timeout=10)
                    r.raise_for_status()
                    self._modelos = [m["name"].split("/", 1)[-1] for m in r.json().get("models", [])
                                     if "generateContent" in m.get("supportedGenerationMethods", [])]
                except Exception as e:
                    _log(f"no pude listar modelos de Gemini: {e}")
                    self._modelos = []
            return list(self._modelos)

    def elegir(self, preferencias, configurado=None, excluir=("tts", "image", "live", "embedding", "audio", "transcribe", "robotics", "omni")):
        if configurado and configurado != "auto":
            return configurado
        disponibles = [m for m in self.modelos() if not any(x in m for x in excluir) and m not in self.retirados]
        for pref in preferencias:
            exactos = [m for m in disponibles if m == pref]
            if exactos:
                return exactos[0]
            parecidos = sorted([m for m in disponibles if pref in m and "preview" not in m and "exp" not in m], reverse=True)
            if parecidos:
                return parecidos[0]
        return preferencias[0]

    def _alternativas(self, modelo):
        """Otros modelos flash disponibles para cuando uno se agota (cada modelo tiene su propio cupo gratis)."""
        import time as _t

        malos = ("tts", "image", "live", "embedding", "audio", "transcribe", "robotics", "omni", "preview", "exp", "thinking")
        modelos = self.modelos()
        with self._lock:
            retirados = set(self.retirados)
            agotados = dict(self.agotados)
        disp = [m for m in modelos if "flash" in m and m != modelo and not any(x in m for x in malos)
                and m not in retirados]
        disp.sort(key=lambda m: ("lite" not in m, [-int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", m)]))
        ahora = _t.time()
        return [m for m in disp if agotados.get(m, 0) < ahora][:3]

    def generar(self, modelo, cuerpo, timeout=30, alternativa=True):
        """Llama al modelo; si está sin cupo (429) o saturado (503), prueba otra clave y luego otros modelos."""
        import time as _t

        with self._lock:
            modelo_bloqueado = self.agotados.get(modelo, 0) > _t.time() or modelo in self.retirados
        if alternativa and modelo_bloqueado:
            for alt in self._alternativas(modelo):
                try:
                    return self.generar(alt, cuerpo, timeout, alternativa=False)
                except RuntimeError as e:
                    if "429" not in str(e) and "503" not in str(e) and not _retirado(e):
                        raise
        try:
            return self._generar(modelo, cuerpo, timeout)
        except RuntimeError as e:
            if _retirado(e):  # Google ha quitado el modelo: no volver a usarlo y saltar a otro
                with self._lock:
                    self.retirados.add(modelo)
                _log(f"{modelo} retirado por Google; lo descarto")
            elif ("429" not in str(e) and "503" not in str(e)) or not alternativa:
                raise
            if not alternativa:
                raise
            if "429" in str(e):
                with self._lock:
                    self.agotados[modelo] = _t.time() + 15 * 60
            for alt in self._alternativas(modelo):
                try:
                    r = self.generar(alt, cuerpo, timeout, alternativa=False)
                    _log(f"{modelo} sin cupo o saturado: respondo con {alt}")
                    return r
                except RuntimeError as e2:
                    if "429" in str(e2):
                        with self._lock:
                            self.agotados[alt] = _t.time() + 15 * 60
                    elif _retirado(e2):
                        with self._lock:
                            self.retirados.add(alt)
                    elif "503" not in str(e2):
                        break
            raise

    def _generar(self, modelo, cuerpo, timeout=30):
        import requests

        cuerpo = dict(cuerpo)
        with self._lock:
            sin_thinking = modelo in self.sin_thinking
        if sin_thinking:
            gc = dict(cuerpo.get("generationConfig", {}))
            gc.pop("thinkingConfig", None)
            cuerpo["generationConfig"] = gc
        for intento in range(3):
            # Captura la clave de esta petición; otra llamada puede rotarla en paralelo.
            with self._lock:
                clave = self.clave
            r = requests.post(f"{API}/models/{modelo}:generateContent", headers={"x-goog-api-key": clave},
                              json=cuerpo, timeout=timeout)
            if r.status_code == 400 and "thinking" in r.text.lower() and intento == 0:
                with self._lock:
                    self.sin_thinking.add(modelo)
                gc = dict(cuerpo.get("generationConfig", {}))
                gc.pop("thinkingConfig", None)
                cuerpo["generationConfig"] = gc
                continue
            if r.status_code == 429 and intento == 0 and self._rotar():
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Gemini {r.status_code}: {r.text[:300]}")
            return r.json()
        raise RuntimeError("Gemini no respondió")


def _retirado(e):
    t = str(e)
    return "Gemini 404" in t and ("no longer available" in t or "not found" in t.lower() or "is not supported" in t)
