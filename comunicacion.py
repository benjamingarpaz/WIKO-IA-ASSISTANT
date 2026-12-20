# -*- coding: utf-8 -*-
"""Contactos, WhatsApp, correo, Google Calendar, dictado y reconocer canciones.
Todo lo que envía algo a otra persona se deja ESCRITO en pantalla y solo se envía tras un "sí" del usuario."""
import base64
import io
import json
import re
import subprocess
import sys
import time
import unicodedata
import wave
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

BASE = Path(__file__).resolve().parent
CONTACTOS = BASE / "contactos.json"


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


def _norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def pegar(texto):
    """Escribe 'texto' en la ventana activa pegándolo (respeta tildes y ñ)."""
    import pyautogui

    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"], input=texto, text=True,
                   creationflags=0x08000000, timeout=10)
    time.sleep(0.15)
    pyautogui.hotkey("ctrl", "v")


# ---------------------------------------------------------------- agenda


class Agenda:
    def __init__(self):
        try:
            self.c = json.loads(CONTACTOS.read_text(encoding="utf-8"))
        except Exception:
            self.c = {}

    def guardar(self, nombre, telefono=None, email=None):
        n = nombre.strip().lower()
        d = self.c.get(n, {})
        if telefono:
            tel = re.sub(r"[^\d+]", "", telefono)
            if not tel.startswith("+"):
                tel = "+34" + tel.lstrip("0") if len(tel) == 9 else "+" + tel
            d["telefono"] = tel
        if email:
            d["email"] = email.strip().lower().replace(" arroba ", "@").replace(" punto ", ".")
        self.c[n] = d
        CONTACTOS.write_text(json.dumps(self.c, ensure_ascii=False, indent=1), encoding="utf-8")
        return n, d

    def buscar(self, nombre):
        q = _norm(nombre)
        for k, v in self.c.items():
            if _norm(k) == q:
                return k, v
        for k, v in self.c.items():
            if q in _norm(k) or _norm(k) in q:
                return k, v
        return None, {}

    def nombres(self):
        return list(self.c)

    def parecidos(self, nombre, umbral=0.72):
        """Todos los contactos que se parecen a 'nombre' (repetidos, con o sin tilde, apodos que contienen el nombre...)."""
        import difflib

        q = _norm(nombre)
        res = []
        for k, v in self.c.items():
            nk = _norm(k)
            r = difflib.SequenceMatcher(None, q, nk).ratio()
            palabras = set(q.split()) & set(nk.split())
            if nk == q or q in nk or nk in q or r >= umbral or palabras:
                res.append((1.0 if nk == q else r, k, v))
        res.sort(key=lambda x: -x[0])
        return [(k, v) for _, k, v in res]


# ---------------------------------------------------------------- WhatsApp


def parecido(a, b):
    """Grado de parecido entre dos nombres (0-1), sin tildes ni mayúsculas; 'benjamin garcia paz' ~ 'Benjamín García Paz (Tú)'."""
    import difflib

    na, nb = _norm(re.sub(r"\(.*?\)", "", a)), _norm(re.sub(r"\(.*?\)", "", b))
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    comunes = set(na.split()) & set(nb.split())
    base = difflib.SequenceMatcher(None, na, nb).ratio()
    corto, largo = sorted((na.split(), nb.split()), key=len)
    contenido = 0.8 if corto and all(w in largo for w in corto) else 0.0  # "beñat" ~ "Beñat Ayestaran"
    return max(base, contenido, len(comunes) / max(len(na.split()), len(nb.split())) * 0.95)


def _raton_al_centro(rect=None):
    """Aparta el ratón de las esquinas (si está en una, pyautogui se para por seguridad)."""
    try:
        import pyautogui

        if rect:
            pyautogui.moveTo((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        else:
            w, h = pyautogui.size()
            pyautogui.moveTo(w // 2, h // 2)
    except Exception:
        pass


class WhatsApp:
    """Maneja WhatsApp de escritorio comprobando lo que hay en pantalla (con Gemini): busca el contacto, lee los
    resultados, abre el chat, verifica la cabecera y solo envía tras confirmación (y tras volver a verificar)."""

    def __init__(self, gemini, modelo, abrir, ui=None):
        self.g, self.modelo, self.abrir, self.ui = gemini, modelo, abrir, ui
        self.chat_abierto = None

    # ---------------------------------------------------------------- ventana y vista
    def _ventana(self, intentos=16):
        """Trae WhatsApp delante; devuelve su rectángulo (izq, arriba, der, abajo) o None."""
        try:
            import sistema_win as sw

            for _ in range(intentos):
                try:
                    sw.accion_ventana("whatsapp", "enfocar")
                    break
                except LookupError:
                    time.sleep(0.5)
            else:
                return None
            time.sleep(0.4)
            if sys.platform == "win32":
                import ctypes
                from ctypes import wintypes

                h = sw.user32.GetForegroundWindow()
                r = wintypes.RECT()
                ctypes.windll.user32.GetWindowRect(h, ctypes.byref(r))
                if "whatsapp" not in sw.ventana_activa().lower():
                    return None
                return (r.left, r.top, r.right, r.bottom)
        except Exception as e:
            _log(f"whatsapp ventana: {e}")
        return None

    def _mirar(self, rect, pregunta, esquema):
        from PIL import ImageGrab

        oculta = False
        if self.ui is not None and getattr(self.ui, "ventana", None) is not None and self.ui.visible:
            try:  # que la ventana de Wiko no tape WhatsApp (antes leía su propio chat como si fueran contactos)
                self.ui.ventana.hide()
                oculta = True
                time.sleep(0.25)
            except Exception:
                pass
        try:
            img = ImageGrab.grab(bbox=rect) if rect else ImageGrab.grab()
        finally:
            if oculta:
                try:
                    self.ui.ventana.show()
                except Exception:
                    pass
        ancho, alto = img.size
        img.thumbnail((1280, 1280))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=70)
        r = self.g.generar(self.modelo, {"contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}},
            {"text": pregunta + " Coordenadas x,y de 0 a 1000 sobre la imagen."}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": esquema,
                                 "thinkingConfig": {"thinkingLevel": "minimal"}}}, timeout=40)
        d = json.loads("".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")))
        return d, (ancho, alto)

    def cabecera(self):
        """Nombre del chat abierto (lo que pone arriba del todo de la conversación)."""
        rect = self._ventana()
        if not rect:
            return None
        d, _ = self._mirar(rect, "Esto es WhatsApp de escritorio. ¿Hay una conversación abierta a la derecha? Di el nombre EXACTO que "
                                 "aparece en la cabecera de esa conversación (arriba). Si no hay ninguna abierta, abierto=false.",
                           {"type": "object", "properties": {"abierto": {"type": "boolean"}, "nombre": {"type": "string"}}, "required": ["abierto"]})
        return d.get("nombre") if d.get("abierto") else None

    # ---------------------------------------------------------------- pasos
    def buscar(self, consulta):
        """Escribe 'consulta' en el buscador de WhatsApp y devuelve los chats/contactos que salen: [{nombre, x, y}]."""
        import pyautogui

        rect = self._ventana(intentos=1)
        if not rect:
            self.abrir("whatsapp:")
            time.sleep(2.0)
            rect = self._ventana()
        if not rect:
            raise RuntimeError("no consigo abrir WhatsApp de escritorio")
        _raton_al_centro(rect)
        res = []
        for intento, texto in enumerate(dict.fromkeys([consulta, _norm(consulta), consulta.split()[0] if consulta.split() else consulta])):
            res = self._buscar_una(rect, texto, espera=1.8 + intento)
            _log(f"whatsapp busca «{texto}»: {[r['nombre'] for r in res]}")
            if res:
                break
        return res

    def _buscar_una(self, rect, consulta, espera):
        import pyautogui

        pyautogui.press("esc")
        time.sleep(0.2)
        pyautogui.hotkey("ctrl", "f")  # buscador de chats
        time.sleep(0.5)
        pyautogui.hotkey("ctrl", "a")
        pegar(consulta)
        time.sleep(espera)
        esquema = {"type": "object", "properties": {
            "texto_buscador": {"type": "string"}, "buscador_x": {"type": "number"}, "buscador_y": {"type": "number"},
            "resultados": {"type": "array", "items": {"type": "object", "properties": {
                "nombre": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"}}, "required": ["nombre", "x", "y"]}}},
            "required": ["texto_buscador", "resultados"]}
        pregunta = (f"Esto es WhatsApp de escritorio. Se ha intentado buscar «{consulta}». Di qué texto hay escrito en el cuadro de "
                    "búsqueda de chats (arriba a la izquierda; vacío si no hay nada) y su centro. Si ese texto coincide con la búsqueda, "
                    "enumera los chats y contactos que salen como resultado (no los mensajes sueltos), con su nombre exacto y el centro "
                    "de su fila; si no coincide, resultados vacío.")
        d, (ancho, alto) = self._mirar(rect, pregunta, esquema)
        if _norm(consulta) not in _norm(d.get("texto_buscador", "")) and d.get("buscador_x") is not None:
            # el atajo no puso el texto en el buscador: se pincha en él y se vuelve a pegar
            pyautogui.click(rect[0] + int(d["buscador_x"] / 1000 * ancho), rect[1] + int(d["buscador_y"] / 1000 * alto))
            time.sleep(0.3)
            pyautogui.hotkey("ctrl", "a")
            pegar(consulta)
            time.sleep(espera)
            d, (ancho, alto) = self._mirar(rect, pregunta, esquema)
        if _norm(consulta) not in _norm(d.get("texto_buscador", "")):
            _log(f"whatsapp: el buscador muestra «{d.get('texto_buscador', '')}», no «{consulta}»")
            return []
        return [{"nombre": it["nombre"].strip(), "x": rect[0] + int(it["x"] / 1000 * ancho), "y": rect[1] + int(it["y"] / 1000 * alto),
                 "consulta": consulta} for it in d.get("resultados", []) if it.get("nombre", "").strip()]

    def _uia_posicion(self, nombre, rect):
        """Centro exacto de la fila de ese chat según la accesibilidad de Windows (más fiable que las coordenadas de la imagen)."""
        try:
            import uiautomation as auto
        except Exception:
            return None
        objetivo = _norm(re.sub(r"\(.*?\)", "", nombre)).strip()
        if not objetivo:
            return None
        mejor = None
        try:
            with auto.UIAutomationInitializerInThread(debug=False):
                auto.SetGlobalSearchTimeout(1)
                raiz = auto.GetForegroundControl()
                if raiz is None:
                    return None
                raiz = raiz.GetTopLevelControl() or raiz
                t0 = time.time()
                for c, _p in auto.WalkControl(raiz, includeTop=False, maxDepth=30):
                    if time.time() - t0 > 2.5:
                        break
                    try:
                        n = _norm(c.Name or "")
                        if not n or c.IsOffscreen or not n.startswith(objetivo[:max(3, len(objetivo))]):
                            continue
                        r = c.BoundingRectangle
                        cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                        # solo filas de la lista de la izquierda, por debajo del buscador
                        if not (rect[0] <= cx <= rect[0] + (rect[2] - rect[0]) * 0.45 and cy > rect[1] + 120 and r.height() < 140):
                            continue
                        if mejor is None or cy < mejor[1]:
                            mejor = (cx, cy)
                    except Exception:
                        continue
        except Exception as e:
            _log(f"whatsapp accesibilidad: {e}")
        return mejor

    def abrir_chat(self, resultado, esperado):
        """Abre el chat y comprueba que la cabecera es la de esa persona (si no, lo intenta otra vez con más precisión)."""
        import pyautogui

        rect = self._ventana(intentos=2)
        nombre = None
        for intento in range(2):
            pos = self._uia_posicion(resultado["nombre"], rect) if rect else None
            if pos:
                _log(f"whatsapp: fila de «{resultado['nombre']}» localizada por accesibilidad")
            elif intento == 1 and rect:
                # segunda vez: se mira solo la columna de la izquierda, ampliada, para afinar la fila
                ancho = rect[2] - rect[0]
                zona = (rect[0], rect[1], rect[0] + int(ancho * 0.45), rect[3])
                d, (aw, ah) = self._mirar(zona, f"Columna de resultados de WhatsApp. Da el centro de la fila del chat «{resultado['nombre']}» "
                                               "(su nombre exacto); si no está, encontrado=false.",
                                          {"type": "object", "properties": {"encontrado": {"type": "boolean"}, "x": {"type": "number"},
                                                                            "y": {"type": "number"}}, "required": ["encontrado"]})
                if not d.get("encontrado"):
                    break
                pos = (zona[0] + int(d["x"] / 1000 * aw), zona[1] + int(d["y"] / 1000 * ah))
            else:
                pos = (resultado["x"], resultado["y"])
            pyautogui.click(*pos)
            time.sleep(1.2)
            nombre = self.cabecera()
            if nombre and parecido(nombre, esperado) >= 0.6:
                self.chat_abierto = nombre
                return nombre
            _log(f"whatsapp: intento {intento + 1}, se abrió «{nombre}» en vez de «{esperado}»")
            if intento == 0:  # se vuelve a la búsqueda para el segundo intento
                pyautogui.hotkey("ctrl", "f")
                time.sleep(0.4)
                pyautogui.hotkey("ctrl", "a")
                pegar(resultado.get("consulta") or esperado)
                time.sleep(1.8)
        raise RuntimeError(f"he abierto un chat que no parece el de {esperado}" + (f" (pone «{nombre}»)" if nombre else ""))

    def abrir_por_telefono(self, telefono, esperado):
        self.abrir(f"whatsapp://send?phone={telefono.lstrip('+')}")
        time.sleep(4)
        nombre = self.cabecera()
        if not nombre:
            raise RuntimeError("WhatsApp no ha abierto el chat de ese número")
        self.chat_abierto = nombre
        return nombre

    def escribir(self, mensaje):
        import pyautogui

        rect = self._ventana()
        if rect:  # el cuadro de escribir está abajo a la derecha
            pyautogui.click(rect[0] + int((rect[2] - rect[0]) * 0.65), rect[3] - 45)
            time.sleep(0.3)
        pyautogui.hotkey("ctrl", "a")
        pegar(mensaje)

    def enviar(self):
        """Antes de pulsar Enter vuelve a comprobar que sigue abierto el MISMO chat."""
        import pyautogui

        ahora = self.cabecera()
        if not ahora or not self.chat_abierto or parecido(ahora, self.chat_abierto) < 0.85:
            raise RuntimeError(f"el chat abierto ya no es el de {self.chat_abierto}")
        pyautogui.press("enter")
        return ahora


def preparar_whatsapp(contacto, mensaje, abrir):
    """(Compatibilidad) Ruta antigua solo con número guardado; la nueva es la clase WhatsApp."""
    nombre, datos = Agenda().buscar(contacto)
    if not datos.get("telefono"):
        raise RuntimeError("sin número guardado")
    abrir(f"whatsapp://send?phone={datos['telefono'].lstrip('+')}&text={quote(mensaje)}")
    time.sleep(4)
    return nombre


def enviar_pendiente():
    import pyautogui

    pyautogui.press("enter")


# ---------------------------------------------------------------- correo (Gmail web)


def preparar_email(para, asunto, cuerpo, abrir):
    url = ("https://mail.google.com/mail/?view=cm&fs=1&to=" + quote(para) + "&su=" + quote(asunto or "") +
           "&body=" + quote(cuerpo or ""))
    abrir(url)
    time.sleep(5)


def enviar_email_pendiente():
    import pyautogui

    pyautogui.hotkey("ctrl", "enter")


# ---------------------------------------------------------------- Google Calendar


def abrir_evento_calendario(titulo, inicio, duracion_min=60, detalles="", abrir=None):
    """Abre Google Calendar con el evento ya rellenado; el usuario solo pulsa Guardar."""
    fin = inicio + timedelta(minutes=duracion_min or 60)
    f = lambda d: d.strftime("%Y%m%dT%H%M%S")  # noqa: E731
    url = ("https://calendar.google.com/calendar/render?action=TEMPLATE&text=" + quote(titulo) +
           f"&dates={f(inicio)}/{f(fin)}&ctz=Europe/Madrid&details=" + quote(detalles or "Creado por Wiko"))
    abrir(url)


# ---------------------------------------------------------------- reconocer una canción (tipo Shazam)


def grabar(segundos=10, dispositivo=None):
    import sounddevice as sd

    datos = sd.rec(int(segundos * 16000), samplerate=16000, channels=1, dtype="int16", device=dispositivo)
    sd.wait()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(datos.tobytes())
    return buf.getvalue()


def reconocer_cancion(gemini, modelo, wav):
    cuerpo = {
        "contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}},
            {"text": ("Este audio se ha grabado con un micrófono y suena una canción. Identifícala. Responde SOLO un JSON: "
                      '{"titulo": "...", "artista": "...", "seguridad": 0-100, "letra_oida": "frase que se oye"}. '
                      "Si no hay música o no la reconoces, titulo vacío.")}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 300, "responseMimeType": "application/json",
                             "thinkingConfig": {"thinkingLevel": "low"}},
    }
    r = gemini.generar(modelo, cuerpo, timeout=60)
    partes = r["candidates"][0]["content"]["parts"]
    txt = "".join(p.get("text", "") for p in partes if not p.get("thought"))
    try:
        return json.loads(txt)
    except Exception:
        return {"titulo": ""}
