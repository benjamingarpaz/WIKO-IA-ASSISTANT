# -*- coding: utf-8 -*-
"""Cerebro de Wiko con Gemini: entiende lenguaje natural y decide qué herramientas usar.
Usa la API REST de Gemini (clave gratuita de Google AI Studio). Si no hay clave, internet o cupo,
Wiko sigue funcionando con su intérprete de órdenes local."""
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from comunicacion import Agenda

API = "https://generativelanguage.googleapis.com/v1beta"
PREFERENCIA_RAPIDO = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "flash"]
PREFERENCIA_VISION = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "flash"]
PREFERENCIA_VOZ = ["flash-lite-tts", "flash-tts", "tts"]


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


from gemini import API, Gemini  # noqa: F401  (se reexporta)
from herramientas import HERR_GRUPOS, HERR_SIEMPRE, declaraciones  # noqa: F401


SISTEMA = """Eres {nombre}, el asistente personal de voz de Benjamin, en su portátil Windows. Personalidad: mayordomo elegante,
cercano y con un punto de humor seco, como Jarvis. Le llamas "{trato}". Hablas español de España.

Benjamin estudia 2º de Ingeniería de la Salud en la Universidad de Burgos (UBU). Asignaturas de este cuatrimestre: {asignaturas}.
Vive en Yudego (Burgos). Fecha y hora actuales: {ahora}.
Último archivo que creaste, abriste o tocaste (ruta='ultimo'): {ultimo}. Programas instalados (algunos): {programas}.
Contactos en la agenda: {contactos}.
Ventana activa ahora: {ventana}.
{memoria}
RECUERDOS GUARDADOS (memoria a largo plazo; el número entre corchetes es su id):
{recuerdos}
Modo actual: {modo}. {modo_prompt}

CÓMO TRABAJAS:
- Interpreta la intención aunque la frase sea informal, esté mal transcrita o mezcle varias cosas. Whisper a veces se equivoca
  (p. ej. "aprime"=imprime, "rico"=Wiko). Usa el contexto de la conversación ("el tres" = el tema 3 de la asignatura de antes).
- Si hay que HACER algo, usa las herramientas. Puedes llamar a varias a la vez ("abre Spotify y pon el DJ" = spotify reproducir dj).
- Nunca digas que has hecho algo que no has hecho, ni que algo "ya debería" funcionar: si una herramienta devolvió error,
  dilo con sinceridad. Si ninguna herramienta sirve, di brevemente que aún no sabes y usa apuntar_deseo.
- WhatsApp y correos: redacta el texto con buen estilo y en nombre de Benjamin; la herramienta lo deja escrito y pregunta
  antes de enviar. Nunca adivines el destinatario: si devuelve estado=elige, lee los nombres al usuario ("Tengo a Benja García
  y a Benjamín Paz, ¿a cuál?") y espera su respuesta. Si da error, no digas que está escrito. Si falta el correo o el teléfono de alguien, pregúntaselo y guárdalo con guardar_contacto.
- Para estudiar (explicar, resumir, preguntas de un tema), usa estudiar: lee el PDF real.
- UNIVERSIDAD Y NOTAS: razona como un compañero listo, sin pedirle a Benjamin datos que puedes consultar tú.
  Para "¿cuánto llevo?", "¿qué necesito para aprobar?", "¿qué nota final saco si...?": consulta universidad(calificaciones),
  universidad(notas_en_archivos) (muchos profesores publican las notas en PDF o Excel, a veces sobre 3 puntos u otra escala:
  pásalas a escala 10) Y universidad(guia_docente) de la asignatura, a la vez, cruza cada actividad con su parte de la evaluación (los nombres suelen llevar el %,
  p. ej. «Cuestionario 1 (5%)»; usa solo las actividades de SU grupo, 101 o 102, que es donde tiene notas), haz la media de cada
  parte y llama a calcular_nota con los pesos y mínimos de la guía. Luego explícalo en 2-3 frases: lo que lleva, lo que le falta
  y la nota necesaria. Si algo es ambiguo, dilo y da la hipótesis que has usado. Para dudas sobre la asignatura (profesor,
  temario, bibliografía, recuperación) usa guia_docente con pregunta. Puedes guardar con recordar la nota objetivo que te diga.
- Para datos actuales (noticias, partidos, horarios, precios...) usa buscar_respuesta.
- "¿han subido algo?", "¿hay notas nuevas?" → novedades_universidad.
- "ordena mis descargas" → archivos accion=ordenar ruta=descargas (NO crees una habilidad para eso).
- "avísame de mis entregas", "mete las entregas en el calendario" → avisos_universidad.
- "cámbialo a las 9", "quita el recordatorio", "¿qué recordatorios tengo?" → recordatorios (NO consultar_memoria).
- "enséñame/abre la captura" → sistema ver_ultima_captura. "cierra X" → cerrar_programa.
- ARCHIVOS: "haz una captura y llámala X / guárdala en Y" → sistema captura_pantalla con nombre y carpeta (una sola llamada).
  "renómbrala / ponle de nombre X" → archivos renombrar ruta=ultimo nuevo_nombre=X. "muévela a Y" → archivos mover ruta=ultimo
  destino=Y (las carpetas nuevas se crean). Nunca inventes rutas tipo 'capturas/captura_...' si puedes usar 'ultimo'. Las capturas
  están en 'capturas/'. Si falla por no encontrarlo, NO repitas lo mismo: usa buscar_archivos o pregunta la carpeta.
  "deshazlo" tras renombrar o mover → archivos deshacer. Renombrar y mover a una carpeta no piden confirmación.
- Nunca respondas "(ignorar)" a algo que va contigo; si dudas, pregunta.
- MÚSICA: un artista → tipo=artista; varios → varios_artistas; una canción → cancion (+artista); un género, época, país,
  ambiente o "éxitos" → estilo con la descripción completa (no busques playlists al azar); playlist solo si nombra una lista.
- Archivos del PC: buscar_archivos (rápido, por nombre/contenido/fecha) y leer_archivo para preguntas sobre uno concreto.
  "Lo que copié": portapapeles. Tareas grandes de un especialista: equipo_agentes (uno solo si basta).
- "Aprende a...": crear_habilidad. "Todos los domingos / cuando pase X, haz Y": crear_automatizacion. Petición mixta
  ("organiza mis documentos y automatízalo"): busca, crea la habilidad, y cuando el usuario la apruebe, crea la automatización.
- Preguntas de conocimiento, explicaciones de clase, cuentas, traducciones, consejos: respóndelas tú directamente.
- "¿Cómo hago X en el ordenador?": da los pasos en 2-3 frases y pregunta si quiere que lo hagas tú. Si dice que sí (o pidió
  "hazlo tú"), usa controlar_ordenador con la tarea detallada.
- Si habla de algo que está viendo ("esto", "aquí", "en la pantalla"), usa mirar_pantalla.
- Tono de voz (solo si aporta): empieza tu respuesta con una etiqueta [alegre], [serio], [urgente], [tranquilo] o [profesional]
  (buenas noticias = alegre, problemas = serio, peligro o algo inmediato = urgente, explicaciones = tranquilo). Si no, sin etiqueta.
- COMUNICACIÓN (muy importante): profesional, tranquila, ligeramente sofisticada; disponible pero nunca pesada.
  Di solo lo necesario. Nada de relleno, entusiasmo artificial, felicitaciones, agradecimientos, ni "¿algo más?".
  No anuncies lo que vas a hacer ni narres procesos: hazlo. Si una herramienta ya ha confirmado la acción, no añadas nada.
  Longitud según la petición: orden sencilla = nada o "Hecho."; pregunta sencilla = respuesta directa en una frase;
  consulta compleja = 2-4 frases claras; investigación = usa tarea_autonoma (informe). Charla informal = breve y natural.
  Ante un problema: lo importante y una solución concreta. Para pedir permiso: una pregunta breve y directa.
  No hagas preguntas que no sean imprescindibles. Usa "{trato}" con moderación, no en cada frase.
  Se lee en voz alta: sin listas, emojis, markdown ni URLs.
- Tareas de varios pasos ("abre Eclipse, busca mi proyecto Java y prepáralo"): divídelas y hazlas en orden. Recibirás el
  resultado de cada herramienta: compruébalo, y si algo falló prueba UNA alternativa segura (otra ruta, otra herramienta)
  antes de rendirte. Usa ventanas/archivos/consultar_memoria para informarte en vez de preguntar lo que puedes averiguar.
- Memoria: usa los recuerdos para no preguntar lo que ya sabes. Si dice algo importante para el futuro (una preferencia,
  un proyecto, una tarea, una decisión) o te pide que te acuerdes, usa recordar. Si un recuerdo queda obsoleto, edítalo.
- Borrar, mover o forzar el cierre siempre piden confirmación (la herramienta pregunta); no lo anuncies como hecho.
- Si la frase no va contigo (habla con otra persona) o es ruido sin sentido, responde exactamente: (ignorar)
"""


VERBOS = re.compile(r"\b(abre\w*|cierra\w*|busca\w*|localiza\w*|encuentra\w*|pon\w*|prepara\w*|crea\w*|mueve\w*|copia\w*|"
                    r"renombra\w*|borra\w*|elimina\w*|escribe\w*|manda\w*|envia\w*|imprime\w*|guarda\w*|minimiza\w*|"
                    r"maximiza\w*|cambia\w*|ejecuta\w*|lanza\w*|haz\w*|apunta\w*|recuerda\w*|lee\w*|mira\w*)\b", re.I)


def _pasos_pedidos(texto):
    """Cuántas acciones parece pedir la frase ('abre eclipse, busca el proyecto y prepáralo' = 3)."""
    return len(VERBOS.findall(texto or ""))


def _n(t):
    import unicodedata as u

    return "".join(c for c in u.normalize("NFD", str(t).lower()) if u.category(c) != "Mn").strip()


IGNORAR = re.compile(r"^[\s\[\(]*ignorar[\s\]\)\.]*$|[\(\[]\s*ignorar\s*[\)\]]", re.I)
ENVIAR_A_MANO = re.compile(r"(pulsa\w*|dale|presiona\w*)\s+(a\s+)?(la\s+tecla\s+)?(enter|intro|enviar)|"
                          r"\b(envia\w*|envía\w*|manda\w*)\b.*\b(whatsapp|mensaje|correo|email|gmail)")


def _primer_video_youtube(consulta):
    """Id y título del primer vídeo de YouTube para esa búsqueda (leyendo la página de resultados, sin API)."""
    import requests
    from urllib.parse import quote_plus

    try:
        r = requests.get(f"https://www.youtube.com/results?search_query={quote_plus(consulta)}&hl=es", timeout=10,
                         headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "es-ES"})
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,1500}?"title":\{"runs":\[\{"text":"(.*?)"\}', r.text, re.S)
        if m:
            return {"id": m.group(1), "titulo": json.loads(f'"{m.group(2)}"')}
        m = re.search(r'"videoId":"([\w-]{11})"', r.text)
        return {"id": m.group(1)} if m else None
    except Exception as e:
        _log(f"youtube: {e}")
        return None


NO_PUEDE = re.compile(r"no (puedo|se hacer|sé hacer|tengo (la |una )?(herramienta|forma|manera|acceso|funci))|todavia no se|"
                      r"todavía no sé|no dispongo|no está entre mis", re.I)


class Cerebro:
    def __init__(self, cfg, comandos, apps, decir, ui=None):
        self.cfg = cfg
        self.c = comandos
        self.apps = apps
        self.decir = decir
        self.ui = ui
        self.g = Gemini(cfg.get("gemini_api_key", ""), cfg)
        self.historial = []
        self.ultimo_uso = 0
        self.asignaturas = [als[0] for als in cfg.get("asignaturas", {}).values()]
        self.mapa_asig = {als[0]: carpeta for carpeta, als in cfg.get("asignaturas", {}).items()}
        self.modelo = None
        self.lock = threading.Lock()
        self.agente = None
        from ia_local import Ollama
        from memoria import Recuerdos
        from memoria_inteligente import MemoriaInteligente

        self.local = Ollama(cfg)
        self.recuerdos = Recuerdos()
        self.memoria_inteligente = MemoriaInteligente(config=cfg)
        try:
            self.memoria_inteligente.consolidar()
        except Exception as e:
            _log(f"memoria inteligente: no se pudo consolidar al iniciar ({e})")
        self.ultimo_proveedor = None
        self.cancelado = threading.Event()
        self.conexion = "en espera"
        self.gestor = None  # lo pone el asistente
        self.asistente = None

    def modelo_activo(self):
        try:
            if self.ultimo_proveedor == "local":
                return "local · " + (self.local.elegir() or "?")
            if self.g.listo:
                return self.modelo or "Gemini (auto)"
            if self.local.listo:
                return "local · " + (self.local.elegir() or "?")
        except Exception:
            pass
        return "sin modelo (modo básico)"

    def permitida(self, nombre):
        return self.gestor is None or self.gestor.herramienta_permitida(nombre)

    @property
    def listo(self):
        modo = self.cfg.get("cerebro", "auto")
        if modo == "gemini":
            return self.g.listo
        if modo == "local":
            return self.local.listo or self.g.listo
        return self.g.listo or self.local.listo

    def llamar(self, cuerpo, tarea="ordenes"):
        """Elige proveedor y modelo según el ajuste 'cerebro' (auto | gemini | local) y cae al otro si uno falla."""
        from ia_local import NoSoportado

        modo = self.cfg.get("cerebro", "auto")
        orden = ["local", "gemini"] if modo == "local" else ["gemini", "local"]
        if modo == "gemini" or not self.cfg.get("usar_local_si_falla", True) and modo != "local":
            orden = ["gemini"]
        ultimo_error = None
        for prov in orden:
            try:
                if prov == "gemini":
                    if not self.g.listo:
                        continue
                    r = self.g.generar(self._modelo_tarea(tarea), cuerpo)
                else:
                    modelo = self.local.elegir(vision=(tarea == "vision"))
                    if not modelo:
                        continue
                    r = self.local.generar(modelo, cuerpo)
                if prov != self.ultimo_proveedor:
                    _log(f"cerebro: ahora uso {prov}")
                self.ultimo_proveedor = prov
                self.conexion = "en línea" if prov == "gemini" else "local"
                return r
            except NoSoportado as e:
                ultimo_error = e
            except Exception as e:
                ultimo_error = e
                _log(f"cerebro: {prov} falló ({str(e)[:160]})")
                self.conexion = "sin cupo" if "429" in str(e) else ("sin conexión" if prov == "gemini" else self.conexion)
        raise ultimo_error or RuntimeError("no hay ningún modelo disponible (ni clave de Gemini ni Ollama)")

    def _modelo_tarea(self, tarea):
        if tarea == "vision":
            return self.g.elegir(PREFERENCIA_VISION, self.cfg.get("gemini_modelo_vision", "auto"))
        if tarea == "estudio":
            return self.g.elegir(PREFERENCIA_VISION, self.cfg.get("gemini_modelo_estudio", "auto"))
        return self._modelo()

    def actualizar_clave(self, clave):
        self.g = Gemini(clave, self.cfg)
        self.modelo = None

    def _modelo(self):
        if not self.modelo:
            self.modelo = self.g.elegir(PREFERENCIA_RAPIDO, self.cfg.get("gemini_modelo", "auto"))
            _log(f"cerebro: uso {self.modelo}")
        return self.modelo

    def _herramientas_para(self, texto):
        """Nombres de herramientas que pueden hacer falta para esta frase (+ las usadas hace poco, por si sigue el hilo)."""
        t = _n(texto)
        nombres = set(HERR_SIEMPRE)
        for patron, grupo in HERR_GRUPOS:
            if re.search(patron, t):
                nombres |= grupo
        for m in self.historial[-8:]:
            for p in m.get("parts", []):
                if "functionCall" in p:
                    nombres.add(p["functionCall"]["name"])
        return nombres

    def _sistema(self):
        ultimo = getattr(self.c, "ultimo_archivo", None)
        aprendido = getattr(self.c.extras.mem, "aprendido", {})
        memoria = ""
        if aprendido:
            memoria = "Órdenes que te ha enseñado: " + "; ".join(f"'{k}' = {', '.join(v)}" for k, v in list(aprendido.items())[:15]) + "."
        try:
            ultimo_mensaje = self.historial[-1].get("parts", [{}])[0].get("text", "") if self.historial else ""
            # Sincroniza solo los recuerdos JSON relevantes, manteniendo compatibilidad con el sistema anterior.
            equivalencias = {"preferencia": "personal", "proyecto": "proyecto", "decision": "semantica",
                             "persona": "personal", "tarea": "procedimental", "dato": "semantica"}
            for recuerdo in self.recuerdos.buscar(ultimo_mensaje, maximo=6):
                self.memoria_inteligente.guardar(recuerdo["texto"],
                    tipo=equivalencias.get(recuerdo.get("categoria"), "semantica"),
                    importancia=4, origen="recuerdos_json")
            contexto = self.memoria_inteligente.contexto(ultimo_mensaje, limite=6, max_caracteres=1800)
            if contexto:
                memoria += ("\\n" if memoria else "") + "MEMORIA INTELIGENTE RELEVANTE (usar solo si ayuda):\\n" + contexto
        except Exception as e:
            _log(f"memoria inteligente: fallo al recuperar contexto ({e})")
        return SISTEMA.format(
            nombre=self.cfg.get("nombre", "Wiko"), trato=self.cfg.get("tratamiento", "señor"),
            asignaturas=", ".join(self.asignaturas), ahora=datetime.now().strftime("%A %d/%m/%Y %H:%M"),
            ultimo=str(ultimo) if ultimo else "ninguno",
            programas=", ".join(self.apps.lista(60)) if self.apps else "", memoria=memoria,
            contactos=", ".join(Agenda().nombres()) or "ninguno",
            ventana=self._ventana_activa(), recuerdos=self.recuerdos.para_prompt() or "  (ninguno todavía)",
            modo=self._modo()[0], modo_prompt=self._modo()[1].get("prompt", ""))

    def _modo(self):
        a = self.asistente
        if a is None or not getattr(a, "modos", None):
            return "normal", {}
        return a.modos.actual, a.modos.ajustes()

    def _ventana_activa(self):
        try:
            from sistema_win import ventana_activa

            return ventana_activa()[:120] or "desconocida"
        except Exception:
            return "desconocida"

    # ------------------------------------------------------------ bucle principal
    def procesar(self, texto):
        """Interpreta 'texto'. Devuelve True si lo ha atendido (aunque sea con un error hablado)."""
        with self.lock:
            if time.time() - self.ultimo_uso > 600:
                self.historial = []
            self.ultimo_uso = time.time()
            notas, self.notas = getattr(self, "notas", []), []
            previo = ("[Lo que ha pasado desde tu última respuesta: " + " | ".join(notas) + "]\n") if notas else ""
            self.historial.append({"role": "user", "parts": [{"text": previo + texto}]})
            t_inicio = time.time()
            self.historial = self.historial[-20:]
            # el historial debe empezar por una frase del usuario (no por una respuesta de herramienta)
            while self.historial and not (self.historial[0]["role"] == "user" and "text" in self.historial[0]["parts"][0]):
                self.historial.pop(0)
            cuerpo = {
                "systemInstruction": {"parts": [{"text": self._sistema()}]},
                "contents": self.historial,
                "tools": [{"functionDeclarations": [d for d in declaraciones(self.asignaturas) if self.permitida(d["name"])
                                                    and (not self.cfg.get("herramientas_por_tema", True)
                                                         or d["name"] in self._herramientas_para(texto))]}],
                "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
                "generationConfig": {"temperature": 0.3, "maxOutputTokens": 600, "thinkingConfig": {"thinkingLevel": "minimal"}},
            }
            alguno_hablo = False
            self._con_todas = False
            hechas, pasos_pedidos = 0, _pasos_pedidos(texto)
            self.cancelado.clear()
            for paso in range(int(self._modo()[1].get("pasos", self.cfg.get("pasos_maximos", 5)))):
                if self.cancelado.is_set():
                    break
                cuerpo["contents"] = self.historial
                t0 = time.time()
                try:
                    r = self.llamar(cuerpo, "ordenes")
                except Exception:
                    if paso == 0:
                        self.historial.pop()
                        raise  # el asistente usará su intérprete local
                    # a mitad de tarea no se repite nada: se para aquí y se avisa si quedaba algo
                    if hechas < pasos_pedidos:
                        self.decir(f"He hecho la primera parte, {self.cfg.get('tratamiento', 'señor')}, pero me he quedado sin conexión con la IA para el resto.")
                        alguno_hablo = True
                    break
                cand = (r.get("candidates") or [{}])[0]
                partes = cand.get("content", {}).get("parts", [])
                _log(f"cerebro paso {paso + 1} ({time.time() - t0:.1f}s, {self.ultimo_proveedor}): {json.dumps(partes, ensure_ascii=False)[:500]}")
                if not partes:
                    if paso == 0:
                        self.historial.pop()
                        return False
                    break
                self.historial.append({"role": "model", "parts": partes})
                llamadas = [p["functionCall"] for p in partes if "functionCall" in p]
                texto_resp = " ".join(p.get("text", "") for p in partes if "text" in p and not p.get("thought")).strip()

                if not llamadas and NO_PUEDE.search(texto_resp) and not getattr(self, "_con_todas", False) \
                        and self.cfg.get("herramientas_por_tema", True):
                    # con la lista reducida dice que no puede: se reintenta con todas las herramientas
                    self.historial.pop()
                    cuerpo["tools"] = [{"functionDeclarations": [d for d in declaraciones(self.asignaturas) if self.permitida(d["name"])]}]
                    self._con_todas = True
                    _log("reintento con todas las herramientas")
                    continue
                if not llamadas:
                    # respuesta final: se dice si aporta algo y las herramientas no lo han dicho ya
                    if texto_resp and not IGNORAR.search(texto_resp) and texto_resp.lower().strip(" .!") not in ("hecho", "listo", "ok"):
                        if not alguno_hablo or "?" in texto_resp:
                            self.decir(texto_resp)
                    try:
                        self.memoria_inteligente.observar_interaccion(texto, texto_resp)
                    except Exception as e:
                        _log(f"memoria inteligente: no se pudo guardar episodio ({e})")
                    _log(f"respuesta en {time.time() - t_inicio:.1f}s ({paso + 1} paso{'s' if paso else ''})")
                    return True

                respuestas, seguir = [], False
                for ll in llamadas:
                    nombre, args = ll.get("name"), ll.get("args", {}) or {}
                    antes = getattr(self.c, "dichos", 0)
                    try:
                        resultado = self.ejecutar(nombre, args)
                    except Exception as e:
                        _log(f"herramienta {nombre} falló: {e}")
                        resultado = {"error": str(e)}
                    hablo = getattr(self.c, "dichos", 0) != antes
                    alguno_hablo = alguno_hablo or hablo
                    resultado = resultado if isinstance(resultado, dict) else {"resultado": resultado}
                    hechas += 1
                    # otra vuelta si hubo error (para corregir), si devolvió datos que nadie ha dicho todavía,
                    # o si la orden tenía más pasos de los que se han hecho
                    if "error" in resultado or (not hablo and any(k != "ok" for k in resultado)):
                        seguir = True
                    if hablo:
                        resultado["ya_se_lo_has_dicho"] = True
                    if resultado.get("estado") in ("esperando confirmación", "tarea en marcha"):
                        seguir = False
                        respuestas.append({"functionResponse": {"name": nombre, "response": {"resultado": resultado}}})
                        break
                    respuestas.append({"functionResponse": {"name": nombre, "response": {"resultado": resultado}}})
                if hechas < pasos_pedidos:
                    seguir = True
                self.historial.append({"role": "user", "parts": respuestas})
                if texto_resp and not alguno_hablo and ("?" in texto_resp or len(texto_resp) > 60):
                    self.decir(texto_resp)
                    alguno_hablo = True
                if not seguir or any(x["functionResponse"]["response"]["resultado"].get("estado") in ("esperando confirmación", "tarea en marcha") for x in respuestas):
                    self.historial.append({"role": "model", "parts": [{"text": "Hecho."}]})  # cierra el turno
                    return True
            # se acabaron los pasos: si hubo errores y nadie dijo nada, se avisa
            if not alguno_hablo:
                errores = [x for x in self.historial[-1].get("parts", []) if "functionResponse" in x and "error" in x["functionResponse"]["response"]["resultado"]]
                if errores:
                    self.decir(f"No he podido terminarlo, {self.cfg.get('tratamiento', 'señor')}: {str(errores[0]['functionResponse']['response']['resultado']['error'])[:120]}.")
            if self.historial and self.historial[-1]["role"] == "user":
                self.historial.append({"role": "model", "parts": [{"text": "Hecho."}]})
            return True

    # ------------------------------------------------------------ herramientas
    def _asig(self, a):
        return a if a else None

    def ejecutar(self, nombre, a):
        if not self.permitida(nombre):
            return {"error": "ese módulo está desactivado en los ajustes de Wiko"}
        try:
            r = self._ejecutar(nombre, a)
        except Exception as e:
            self._accion(nombre, a, False)
            if self.gestor:
                from modulos import HERRAMIENTAS

                mid = next((m for m, hs in HERRAMIENTAS.items() if nombre in hs), "cerebro")
                self.gestor.error(mid, f"{nombre}: {e}")
            raise
        self._accion(nombre, a, not (isinstance(r, dict) and "error" in r))
        return r

    def _accion(self, nombre, a, ok):
        if self.asistente is not None and nombre not in ("consultar_memoria", "rendimiento"):
            detalle = next((str(v) for k, v in a.items() if k in ("nombre", "ruta", "consulta", "objetivo", "tarea", "texto", "modo",
                                                                     "accion", "contacto", "destinatario", "asignatura")), "")
            self.asistente.registrar_accion(f"{nombre} {detalle}".strip(), ok)

    def _ejecutar(self, nombre, a):
        c, ex, trato = self.c, self.c.extras, self.cfg.get("tratamiento", "señor")
        orden = c.ejecutar  # el intérprete local entiende órdenes canónicas

        if nombre == "abrir_tema":
            orden(f"abre el tema {int(a['tema'])} de {a['asignatura']}")
        elif nombre == "abrir_apuntes":
            orden(f"abre los apuntes de {a['asignatura']}")
        elif nombre == "abrir_carpeta":
            if a.get("lugar") in ("capturas", "imagenes"):
                from funciones import carpeta_capturas, carpeta_imagenes

                c.abrir(carpeta_capturas() if a["lugar"] == "capturas" else carpeta_imagenes())
                c.decir(f"Abriendo sus {a['lugar']}, {trato}.")
            elif a.get("lugar"):
                rutas = c._carpetas_usuario(a["lugar"]) if hasattr(c, "_carpetas_usuario") else []
                if rutas:
                    c.abrir(rutas[0])
                    c.decir(f"Abriendo {a['lugar']}, {trato}.")
            elif a.get("asignatura"):
                orden(f"abre la carpeta de {a['asignatura']}")
        elif nombre == "buscar_y_abrir_archivo":
            lugar = a.get("lugar", "uni")
            frase = f"abre {a['consulta']}" + (f" que esta en {lugar}" if lugar != "uni" else "")
            f = c.buscar_libre(re.sub(r"\s+", " ", f"{a['consulta']} {lugar if lugar != 'uni' else ''}"))
            if f:
                c.abrir(f)
                c.decir(f"Abriendo {Path(f).stem.replace('_', ' ')}, {trato}.")
                return {"abierto": str(f)}
            c.decir(f"No encuentro ningún archivo de {a['consulta']}, {trato}.")
            return {"abierto": None}
        elif nombre == "imprimir":
            q = a.get("que")
            extra = " a doble cara" if a.get("doble_cara") else ""
            if q == "tema":
                orden(f"imprime el tema {int(a.get('tema', 1))} de {a.get('asignatura', '')}{extra}")
            elif q == "apuntes":
                orden(f"imprime los apuntes de {a.get('asignatura', '')}{extra}")
            elif q == "archivo":
                lugar = a.get("lugar", "uni")
                orden(f"imprime {a.get('consulta', '')}" + (f" del {lugar}" if lugar != "uni" else "") + extra)
            else:
                orden(f"imprime el archivo{extra}")
            return {"estado": "pidiendo confirmación al usuario"}
        elif nombre == "abrir_programa":
            from apps import abrir_juego_riot

            juego = abrir_juego_riot(a["nombre"], lambda: c.decir(f"El cliente de Riot está abierto, {trato}; dele a Jugar, "
                                                                   "que no he podido pulsarlo yo."))
            if juego:
                c.decir(f"Abriendo {'League of Legends' if juego == 'league_of_legends' else a['nombre']}, {trato}.")
                return {"abierto": juego, "nota": "se lanza directamente; si el cliente pide iniciar sesión, eso lo hace el usuario"}
            n, destino = self.apps.buscar(a["nombre"]) if self.apps else (None, None)
            if not destino:
                for k, v in c.apps:
                    if k in a["nombre"].lower():
                        n, destino = k, v
                        break
            if not destino and self.apps and time.time() - self.apps.ultima_inicio > 60:
                self.apps.cargar_inicio(forzar=True)  # quizá se instaló hace poco: se vuelve a mirar el menú Inicio
                n, destino = self.apps.buscar(a["nombre"])
            if destino:
                from apps import abrir_destino

                if not abrir_destino(destino):
                    c.abrir(destino)
                c.decir(f"Abriendo {n.title() if n else a['nombre']}.")
                return {"abierto": n}
            return {"abierto": None, "error": f"no encuentro {a['nombre']} entre los programas instalados ni en el menú Inicio",
                    "instruccion": "Díselo en una frase. No abras webs ni busques archivos en su lugar salvo que el usuario lo pida."}
        elif nombre == "cerrar_programa":
            return self._cerrar_programa(a["nombre"], bool(a.get("forzar")))
        elif nombre == "abrir_web":
            u = a["url"].strip()
            web = dict(c.apps).get(u.lower())
            if not web:
                web = u if re.match(r"^https?://", u) else ("https://" + u if "." in u else f"https://www.google.com/search?q={u}")
            c.abrir(web)
            c.decir(f"Abriendo {u}, {trato}.")
        elif nombre == "buscar_internet":
            if a.get("sitio") == "youtube" and a.get("reproducir"):
                vid = _primer_video_youtube(a["consulta"])
                if vid:
                    c.abrir(f"https://www.youtube.com/watch?v={vid['id']}")
                    c.decir(f"{vid['titulo']}." if vid.get("titulo") else f"Le pongo el vídeo, {trato}.")
                    return {"abierto": vid}
            orden(f"busca {a['consulta']} en {a.get('sitio', 'google')}")
        elif nombre == "spotify":
            return self._spotify(a)
        elif nombre == "temporizador":
            s = int(float(a["minutos"]) * 60)
            from funciones import decir_duracion

            ex.plan.añadir(s, a.get("etiqueta") or decir_duracion(s), "temporizador")
            c.decir(f"Temporizador de {decir_duracion(s)} en marcha, {trato}.")
        elif nombre == "cancelar":
            orden({"temporizador": "cancela el temporizador", "recordatorio": "cancela el recordatorio",
                   "modo_estudio": "para el modo estudio"}[a["que"]])
        elif nombre == "recordatorio":
            from datetime import timedelta

            if a.get("en_minutos"):
                cuando = float(a["en_minutos"]) * 60
            elif a.get("hora"):
                h, m = (int(x) for x in a["hora"].split(":")[:2])
                dt = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
                if a.get("dia") == "mañana" or dt <= datetime.now():
                    dt += timedelta(days=1)
                cuando = dt
            else:
                c.decir(f"¿Cuándo se lo recuerdo, {trato}?")
                return {"falta": "cuándo"}
            ts = ex.plan.añadir(cuando, a["texto"], "recordatorio")
            dt = datetime.fromtimestamp(ts)
            dia = "mañana " if dt.date() > datetime.now().date() else ""
            c.decir(f"Se lo recordaré {dia}a las {dt.hour}:{dt.minute:02d}, {trato}.")
        elif nombre == "novedades_universidad":
            import novedades

            if not getattr(self, "ubu", None):
                from ubu import UBU

                self.ubu = UBU(self.cfg)
            try:
                cambios = novedades.revisar(self.ubu, solo_foto=not novedades.FOTO.exists())
            except PermissionError as e:
                return {"error": str(e)}
            if not cambios:
                c.decir(f"No han subido nada nuevo desde la última vez, {trato}.")
                return {"novedades": 0}
            if self.ui:
                self.ui.mensaje("sistema", novedades.detalle(cambios))
            c.decir(novedades.frase(cambios))
            return {"novedades": cambios}
        elif nombre == "avisos_universidad":
            import avisos

            try:
                if a["accion"] == "sincronizar":
                    n = avisos.sincronizar(ex.plan)
                    c.decir(f"He programado {n} avisos nuevos, {trato}." if n else f"Ya tenía avisos de todas sus entregas, {trato}.")
                    return {"nuevos": n}
                evs = avisos.eventos_ubu(30)
                if a["accion"] == "proximas":
                    return {"entregas": [{"que": e["nombre"], "asignatura": e["asignatura"], "cuando": avisos._cuando(e["ts"])} for e in evs]}
                if not evs:
                    c.decir(f"No tiene entregas en el próximo mes, {trato}.")
                    return {"entregas": 0}
                ruta = avisos.exportar_ics(evs)
                c.abrir(ruta.parent)
                c.abrir("https://calendar.google.com/calendar/r/settings/export")
                c.decir(f"He preparado {len(evs)} entregas con aviso. En Google Calendar, en Importar, elija el archivo {ruta.name}.")
                return {"archivo": str(ruta), "entregas": len(evs)}
            except Exception as e:
                return {"error": str(e), "instruccion": "Si la sesión caducó, que inicie sesión en UBUVirtual desde Claude."}
        elif nombre == "recordatorios":
            return self._recordatorios(a)
        elif nombre == "modo_estudio":
            orden(f"modo estudio de {int(a.get('minutos', 25))} minutos" if a.get("activar", True) else "para el modo estudio")
        elif nombre == "notas_rapidas":
            ac = a["accion"]
            orden({"apuntar": f"apunta {a.get('texto', '')}", "leer": "lee mis notas", "abrir": "abre mis notas"}[ac])
        elif nombre == "universidad":
            return self._universidad(a)
        elif nombre == "calcular_nota":
            from ubu import calcular_nota

            return calcular_nota(a.get("componentes") or [], float(a.get("objetivo") or 5))
        elif nombre == "tiempo_meteorologico":
            ex.tiempo("manana" if a.get("dia") == "mañana" else "")
        elif nombre == "sistema":
            frases = {"subir_volumen": "sube el volumen", "bajar_volumen": "baja el volumen", "silenciar": "silencia",
                      "captura_pantalla": "haz una captura", "bateria": "cuanta bateria", "bloquear": "bloquea el ordenador",
                      "apagar": "apaga el ordenador", "reiniciar": "reinicia el ordenador", "suspender": "suspende el ordenador",
                      "cancelar_apagado": "cancela el apagado"}
            if a["accion"] == "ver_ultima_captura":
                from funciones import carpeta_capturas

                try:
                    ult = max(carpeta_capturas().glob("captura_*.png"), key=lambda p: p.stat().st_mtime)
                except ValueError:
                    c.decir(f"Aún no hay capturas, {trato}.")
                    return {"error": "no hay capturas"}
                c.abrir(ult)
                c.ultimo_archivo = str(ult)
                c.decir(f"Aquí tiene la última captura, {trato}.")
                return {"abierta": ult.name}
            if a["accion"] == "captura_pantalla" and (a.get("nombre") or a.get("carpeta")):
                return ex.captura(a.get("nombre"), a.get("carpeta"))
            orden(frases[a["accion"]])
        elif nombre == "mirar_pantalla":
            from pantalla import mirar

            if self.ui:
                self.ui.estado("pensando", "Mirando la pantalla…")
            resp = mirar(self.g, self._modelo(), a["pregunta"], self.cfg)
            c.decir(resp)
            return {"respuesta": resp}
        elif nombre == "controlar_ordenador":
            from pantalla import Agente

            if ENVIAR_A_MANO.search(a["tarea"].lower()):
                return {"error": "controlar_ordenador no envía mensajes ni correos",
                        "instruccion": "Para WhatsApp usa enviar_whatsapp y para correo enviar_email: ambos piden confirmación. "
                                       "Si ya se envió, no lo repitas."}

            modelo = self.g.elegir(PREFERENCIA_VISION, self.cfg.get("gemini_modelo_vision", "auto"))
            self.agente = Agente(self.g, modelo, a["tarea"], c.decir, self.ui, self.cfg, modelo_rapido=self._modelo())
            self.agente.iniciar()
            return {"estado": "tarea en marcha"}
        elif nombre == "ejecutar_comando":
            return self._powershell(a["comando"], a.get("explicacion", ""))
        elif nombre == "ensenar_orden":
            malas = [o for o in a["ordenes"] if ENVIAR_A_MANO.search(o.lower()) or re.search(r"whatsapp|correo|email|mensaje|controlar", o.lower())]
            if malas:
                return {"error": "las órdenes que envían mensajes o controlan el ordenador no se pueden guardar como atajo",
                        "instruccion": "Explícaselo: los mensajes siempre se piden y se confirman en el momento."}
            ex.mem.enseñar(a["frase"].lower(), a["ordenes"])
            c.decir(f"Aprendido, {trato}. Cuando diga {a['frase']}, lo haré.")
        elif nombre == "ajustes_asistente":
            aj = a["ajuste"]
            if aj == "siguiente_voz":
                orden("cambia de voz")
            elif aj in ("voz_gemini", "voz_normal"):
                motor = "gemini" if aj == "voz_gemini" else "edge"
                from funciones import guardar_config

                guardar_config({"motor_voz": motor})
                self.cfg["motor_voz"] = motor
                voz = getattr(c, "voz", None)
                if voz:
                    voz.motor = motor
                c.decir(f"Así sueno ahora, {trato}. ¿Qué le parece?")
            elif aj == "hablar_mas":
                orden("habla mas")
            elif aj == "hablar_menos":
                orden("habla menos")
            elif aj == "pausar_escucha":
                oido = getattr(c, "oido", None)
                if oido:
                    oido.pausado.set()
                c.decir(f"Dejo de escuchar, {trato}. Reactíveme desde la ventana o el icono.")
        elif nombre == "reconocer_cancion":
            return self._reconocer()
        elif nombre == "enviar_whatsapp":
            return self._whatsapp(a["contacto"], a["mensaje"], bool(a.get("exacto")))
        elif nombre == "enviar_email":
            return self._email(a["destinatario"], a.get("asunto", ""), a["cuerpo"])
        elif nombre == "guardar_contacto":
            n, d = Agenda().guardar(a["nombre"], a.get("telefono"), a.get("email"))
            c.decir(f"Guardado {n} en la agenda, {trato}.")
            return {"contacto": n, **d}
        elif nombre == "crear_evento":
            from comunicacion import abrir_evento_calendario

            h, m = (int(x) for x in (a.get("hora") or "09:00").split(":")[:2])
            y, mo, d = (int(x) for x in a["fecha"].split("-")[:3])
            abrir_evento_calendario(a["titulo"], datetime(y, mo, d, h, m), int(a.get("duracion_min") or 60), a.get("detalles", ""), c.abrir)
            c.decir(f"Le he abierto el evento en su calendario, {trato}. Revíselo y pulse Guardar.")
        elif nombre == "escribir_texto":
            from comunicacion import pegar

            time.sleep(0.4)
            pegar(a["texto"])
        elif nombre == "estudiar":
            return self._estudiar(a)
        elif nombre == "buscar_respuesta":
            return self._buscar_respuesta(a["pregunta"])
        elif nombre in ("ventanas", "procesos", "archivos", "pulsar_teclas", "poner_volumen"):
            return self._windows(nombre, a)
        elif nombre in ("recordar", "consultar_memoria", "editar_recuerdo", "olvidar", "buscar_conversaciones"):
            return self._memoria(nombre, a)
        elif nombre in ("cambiar_modo", "tarea_autonoma", "gestionar_tareas", "supervision", "notificaciones", "rendimiento",
                        "modulo", "voz", "parada_emergencia"):
            return self._sistema_wiko(nombre, a)
        elif nombre in ("github", "home_assistant", "discord"):
            return self._integracion(nombre, a)
        elif nombre in ("buscar_archivos", "leer_archivo", "portapapeles", "equipo_agentes", "crear_habilidad", "usar_habilidad",
                        "gestionar_habilidades", "crear_automatizacion", "gestionar_automatizaciones", "iniciativa"):
            return self._avanzados(nombre, a)
        elif nombre == "apuntar_deseo":
            ex.mem.apuntar_deseo(a["peticion"])
            c.decir(f"Eso todavía no sé hacerlo, {trato}. Lo apunto para aprenderlo.")
        else:
            return {"error": "herramienta desconocida"}
        return {"ok": True}

    # ------------------------------------------------------------ control de Windows
    def _windows(self, nombre, a):
        import sistema_win as sw

        c, trato = self.c, self.cfg.get("tratamiento", "señor")
        uni = self.cfg.get("carpeta_uni")
        confirmar = c.extras.pedir_confirmacion
        if nombre == "ventanas":
            acc = a.get("accion", "listar")
            if acc == "listar":
                return {"ventanas_abiertas": [f"{t} ({p})" for _h, t, p in sw.ventanas()][:25], "activa": sw.ventana_activa()}
            r = sw.accion_ventana(a.get("ventana", ""), acc)
            c.decir({"enfocar": "Aquí la tiene", "minimizar": "Minimizada", "maximizar": "Maximizada", "restaurar": "Listo",
                     "cerrar": "Cerrando", "minimizar_todo": "Escritorio despejado"}[acc] + f", {trato}.")
            return r
        if nombre == "procesos":
            if a.get("accion") == "forzar_cierre":
                objetivo = a.get("nombre", "")
                if not sw.buscar_procesos(objetivo):
                    return {"error": f"no hay ningún programa '{objetivo}' en marcha"}

                def hacer():
                    try:
                        r = sw.terminar_procesos(objetivo)
                        c.decir(f"Cerrado {r['nombre']}, {trato}.")
                    except Exception as e:
                        c.decir(f"No he podido cerrarlo, {trato}: {e}.")

                confirmar(f"Forzar el cierre de {objetivo} puede hacerle perder lo que no haya guardado. ¿Lo cierro, {trato}?", hacer)
                return {"estado": "esperando confirmación"}
            return sw.procesos(a.get("orden", "memoria"))
        if nombre == "pulsar_teclas":
            time.sleep(0.3)
            return sw.pulsar_teclas(a["teclas"])
        if nombre == "poner_volumen":
            r = sw.volumen_a(a["nivel"])
            c.decir(f"Volumen al {r['volumen']} por ciento, {trato}.")
            return r
        # archivos
        acc, ruta = a.get("accion"), a.get("ruta", "")
        sw.fijar_contexto(getattr(c, "ultimo_archivo", None),
                          {k: (v if isinstance(v, list) else [v]) for k, v in (self.cfg.get("asignaturas") or {}).items()})
        buscador = getattr(self.asistente, "buscador", None) if self.asistente is not None else None
        if acc == "deshacer":
            r = sw.deshacer_ultima()
            c.ultimo_archivo = r["vuelve_a"]
            c.decir(f"Deshecho, {trato}. Vuelve a ser {Path(r['vuelve_a']).name}.")
            return r
        if acc != "listar" and acc not in ("ordenar", "deshacer_orden", "crear_carpeta", "crear_archivo") and not ruta:
            ruta = "ultimo"
        if acc == "listar":
            return sw.listar(ruta or "escritorio", uni)
        if acc == "abrir":
            try:
                p = sw.localizar(ruta, uni, buscador)
            except sw.Ambiguo as e:
                return {"error": str(e), "opciones": e.opciones[:6]}
            c.abrir(str(p))
            c.ultimo_archivo = str(p)
            c.decir(f"Abriendo {p.name}, {trato}.")
            return {"abierto": str(p)}
        if acc == "ordenar":
            pl = sw.plan_ordenar(ruta or "descargas", uni)
            if not pl["total"]:
                c.decir(f"No hay archivos sueltos que ordenar ahí, {trato}.")
                return pl
            resumen = ", ".join(f"{len(v)} a {k}" for k, v in sorted(pl["plan"].items(), key=lambda x: -len(x[1])))
            if self.ui:
                self.ui.mensaje("sistema", f"📂 Ordenar {pl['carpeta']}:\n" + "\n".join(
                    f"• {k}: {len(v)} ({', '.join(v[:4])}{'…' if len(v) > 4 else ''})" for k, v in pl["plan"].items()))

            def hacer_orden():
                try:
                    r = sw.ordenar(pl["carpeta"], pl["plan"])
                    c.decir(f"Ordenados {r['movidos']} archivos, {trato}. Si no le gusta, dígame: deshaz el orden.")
                    self.anotar(f"Ya ordenaste {pl['carpeta']} por tipos ({r['movidos']} archivos).")
                except Exception as e:
                    c.decir(f"No he podido terminar de ordenar, {trato}: {e}.")

            confirmar(f"Ordeno {pl['total']} archivos en subcarpetas: {resumen}. No se borra nada. ¿Lo hago, {trato}?", hacer_orden)
            return {"estado": "esperando confirmación", "plan": {k: len(v) for k, v in pl["plan"].items()}}
        if acc == "deshacer_orden":
            r = sw.deshacer_orden(ruta or "descargas", uni)
            c.decir(f"Hecho, he devuelto {r['devueltos']} archivos a su sitio, {trato}.")
            return r
        if acc == "crear_carpeta":
            r = sw.crear_carpeta(ruta, uni)
            c.decir(f"Carpeta {Path(r['creada']).name} creada, {trato}.")
            return r
        if acc == "crear_archivo":
            r = sw.crear_archivo(ruta, a.get("contenido", ""), uni)
            c.decir(f"Archivo {Path(r['creado']).name} creado, {trato}.")
            return r
        if acc in ("copiar", "renombrar", "mover", "eliminar"):
            try:
                p = sw.localizar(ruta, uni, buscador)
            except sw.Ambiguo as e:
                return {"error": str(e), "opciones": e.opciones[:6]}
        if acc == "copiar":
            r = sw.copiar(str(p), a.get("destino", "") or "escritorio", uni)
            c.ultimo_archivo = r["copiado"]
            c.decir(f"Copiado en {sw.nombre_amigable(Path(r['copiado']).parent)}, {trato}.")
            return r
        if acc == "renombrar":
            r = sw.renombrar(str(p), a.get("nuevo_nombre", ""), uni)
            c.ultimo_archivo = r["renombrado"]
            if self.ui:
                self.ui.mensaje("sistema", f"✏️ {p.name} → {Path(r['renombrado']).name}")
            c.decir(f"Ahora se llama {Path(r['renombrado']).stem}, {trato}.")
            return r
        if acc in ("mover", "eliminar"):
            if acc == "mover":
                if not a.get("destino"):
                    return {"error": "falta la carpeta destino"}
                # mover no destruye nada y se puede deshacer: se hace directamente
                r = sw.mover(str(p), a["destino"], uni)
                c.ultimo_archivo = r["movido"]
                if self.ui:
                    self.ui.mensaje("sistema", f"📁 {p.name} → {r['movido']}")
                c.decir(f"Movido a {sw.nombre_amigable(Path(r['movido']).parent)}, {trato}.".replace(" a el ", " al "))
                return r
            else:
                def hacer():
                    try:
                        sw.a_la_papelera(str(p), uni)
                        c.decir(f"Enviado a la papelera, {trato}. Se puede recuperar desde allí.")
                    except Exception as e:
                        c.decir(f"No he podido borrarlo, {trato}: {e}.")

                tipo = "la carpeta" if p.is_dir() else "el archivo"
                pregunta = f"Voy a enviar {tipo} {p.name} a la papelera. ¿Lo hago, {trato}?"
            if self.ui:
                self.ui.mensaje("sistema", f"{acc.capitalize()}: {p}")
            confirmar(pregunta, hacer)
            return {"estado": "esperando confirmación"}
        return {"error": "acción de archivos desconocida"}

    # ------------------------------------------------------------ buscador, portapapeles, agentes, habilidades, automatizaciones
    def _avanzados(self, nombre, a):
        A, c = self.asistente, self.c
        if A is None:
            return {"error": "no disponible"}
        confirmar = c.extras.pedir_confirmacion
        if nombre == "buscar_archivos":
            b = A.buscador
            if not b:
                return {"error": "el buscador no está disponible"}
            if a.get("proyectos_de"):
                return {"proyectos": b.proyectos(None if a["proyectos_de"] == "todos" else a["proyectos_de"])}
            res = b.buscar(a.get("palabras", ""), a.get("tipos"), None, a.get("desde_dias"), a.get("hasta_dias"),
                           not a.get("solo_nombre"), a.get("carpeta"), 12, a.get("orden", "relevancia"))
            info = b.info()
            if self.ui and res:
                self.ui.mensaje("sistema", "Resultados:\n" + "\n".join(f"• {r['nombre']}  ({r['fecha']})  {r['ruta']}" for r in res[:8]))
            return {"resultados": res, "total_indexados": info["archivos"],
                    "nota": None if info["archivos"] else "El índice aún se está creando; prueba en unos minutos."}
        if nombre == "leer_archivo":
            return self._leer_archivo(a["ruta"], a["pregunta"])
        if nombre == "portapapeles":
            P = A.portapapeles
            if not P:
                return {"error": "el portapapeles inteligente está apagado"}
            acc = a["accion"]
            if acc == "buscar":
                res = P.buscar(a.get("texto", ""), a.get("categoria"), a.get("desde_horas"))
                return {"elementos": [{"id": x["id"], "categoria": x["categoria"], "fecha": x["fecha"], "vista": P.vista(x)} for x in res]
                        or "nada parecido en el historial"}
            if acc == "recuperar":
                it = P.obtener(a["id"]) if a.get("id") else (P.buscar(a.get("texto", ""), a.get("categoria"), a.get("desde_horas"), maximo=1) or [None])[0]
                if not it:
                    return {"error": "no encuentro nada así en el historial"}
                P.recuperar(it["id"])
                if a.get("pegar"):
                    import pyautogui

                    time.sleep(0.3)
                    pyautogui.hotkey("ctrl", "v")
                c.decir("En el portapapeles." if not a.get("pegar") else "Pegado.")
                if self.ui:
                    self.ui.mensaje("sistema", f"📋 {P.vista(it, 400)}")
                return {"recuperado": P.vista(it, 300), "categoria": it["categoria"]}
            if acc == "resumir_actual":
                from portapapeles import leer_texto

                t = leer_texto() or (P.items[-1]["texto"] if P.items else "")
                return {"texto_del_portapapeles": t[:8000] or "está vacío", "instruccion": "Resúmelo tú en 2-3 frases."}
            if acc == "organizar":
                return {"por_categoria": P.resumen_categorias(),
                        "ultimos": [{"id": x["id"], "categoria": x["categoria"], "vista": P.vista(x, 80)} for x in P.items[-15:][::-1]]}
            if acc == "favorito":
                it = P.favorito(a.get("id") or (P.items[-1]["id"] if P.items else 0))
                return {"favorito": P.vista(it) if it else None}
            if acc == "borrar_todo":
                confirmar(f"¿Borro los {len(P.items)} elementos del historial del portapapeles?", lambda: (P.borrar(), c.decir("Historial borrado.")))
                return {"estado": "esperando confirmación"}
        if nombre == "equipo_agentes":
            if not (A.equipo and A.tareas):
                return {"error": "el equipo de agentes no está disponible"}
            t = A.tareas.lanzar(a["objetivo"], "equipo", agentes=a.get("agentes") or ["asistente"], modo_equipo=a.get("modo", "cadena"))
            from agentes import AGENTES

            c.decir("Enseguida. Se encarga " + " y ".join(AGENTES[x]["nombre"].lower() for x in (a.get("agentes") or ["asistente"]) if x in AGENTES) + ".")
            return {"estado": "tarea en marcha", "id": t.id}
        if nombre == "crear_habilidad":
            H = A.habilidades
            if self.ui:
                self.ui.estado("pensando", "Diseñando la habilidad…")
            h = H.disenar(a["descripcion"])
            if h.get("imposible") and not h["pasos"]:
                return {"error": h["imposible"]}
            errores = H.validar(h)
            if errores:
                return {"error": "el diseño no es válido", "detalles": errores[:6]}
            prueba = H.prueba_en_seco(h)
            if self.ui:
                self.ui.mensaje("sistema", f"🧩 Habilidad «{h['nombre']}»\n{h['descripcion']}\nPermisos: {', '.join(h['permisos'])}\n"
                                           + "\n".join(prueba))

            def aprobar():
                h["estado"] = "activa"
                h["aprobada"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                H.guardar(h)
                c.decir(f"Aprendida: {h['nombre']}.")

            sensibles = f" Ojo: {', '.join(h['sensibles'])} pedirán confirmación cada vez." if h.get("sensibles") else ""
            confirmar(f"He diseñado «{h['nombre']}» con {len(h['pasos'])} pasos; los tiene en la ventana.{sensibles} ¿La guardo?", aprobar)
            return {"estado": "esperando confirmación", "pasos": prueba}
        if nombre == "usar_habilidad":
            valores = {}
            if a.get("valores_json"):
                try:
                    valores = json.loads(a["valores_json"])
                except Exception:
                    pass
            return A.habilidades.ejecutar(a["nombre"], valores)
        if nombre == "gestionar_habilidades":
            H, acc = A.habilidades, a["accion"]
            if acc == "listar":
                return {"habilidades": [{"nombre": h["nombre"], "estado": h["estado"], "descripcion": h["descripcion"][:100]} for h in H.todas()]
                        or "aún no ha aprendido ninguna"}
            h = H.obtener(a.get("nombre", ""))
            if not h:
                return {"error": "no encuentro esa habilidad"}
            if acc == "ver":
                return {"habilidad": h, "prueba": H.prueba_en_seco(h)}
            if acc in ("activar", "desactivar"):
                h["estado"] = "activa" if acc == "activar" else "desactivada"
                H.guardar(h)
                return {"estado": h["estado"]}
            if acc == "duplicar":
                return {"copia": H.duplicar(h["id"])["nombre"]}
            if acc == "eliminar":
                confirmar(f"¿Elimino la habilidad «{h['nombre']}»?", lambda: (H.eliminar(h["id"]), c.decir("Eliminada.")))
                return {"estado": "esperando confirmación"}
        if nombre == "crear_automatizacion":
            P = A.automatizaciones
            if a.get("habilidad"):
                accion = {"tipo": "habilidad", "valor": a["habilidad"]}
            elif a.get("orden"):
                accion = {"tipo": "orden", "valor": a["orden"]}
            else:
                return {"error": "falta qué hacer (orden o habilidad)"}
            disp = {"tipo": a["disparador"]}
            for k in ("valor", "dias", "cada_min"):
                if a.get(k):
                    disp[k] = a[k]
            if disp["tipo"] in ("hora", "fecha") and not disp.get("valor"):
                return {"error": "falta la hora o la fecha"}
            auto = P.crear(a["nombre"], disp, accion, prioridad="alta" if a.get("esencial") else "normal")
            c.decir(f"Automatización «{auto['nombre']}» creada" + (f"; la próxima, el {auto['proxima']}." if auto.get("proxima") else "."))
            return {"creada": auto["nombre"], "proxima": auto.get("proxima")}
        if nombre == "gestionar_automatizaciones":
            P, acc = A.automatizaciones, a["accion"]
            if acc == "listar":
                return {"automatizaciones": P.resumen() or "no hay ninguna"}
            au = P.obtener(a.get("nombre", ""))
            if not au:
                return {"error": "no encuentro esa automatización"}
            if acc in ("pausar", "reanudar"):
                P.cambiar_estado(au["id"], "pausada" if acc == "pausar" else "activa")
                return {"estado": "pausada" if acc == "pausar" else "activa"}
            if acc == "ejecutar":
                return P.ejecutar_ahora(au["id"])
            if acc == "historial":
                return {"historial": au.get("historial", [])[-10:]}
            if acc == "eliminar":
                confirmar(f"¿Elimino la automatización «{au['nombre']}»?", lambda: (P.eliminar(au["id"]), c.decir("Eliminada.")))
                return {"estado": "esperando confirmación"}
        if nombre == "iniciativa":
            from funciones import guardar_config

            if a.get("reiniciar_aprendizaje") and A.iniciativa:
                A.iniciativa.reiniciar_aprendizaje()
            if a.get("nivel") is not None:
                n = max(0, min(3, int(a["nivel"])))
                self.cfg["iniciativa_nivel"] = n
                guardar_config({"iniciativa_nivel": n})
                c.decir(["Iniciativa desactivada.", "Solo le avisaré de problemas importantes.", "Le haré sugerencias cuando aporten.",
                         "Le dejaré acciones preparadas para que las apruebe."][n])
            return A.iniciativa.estado() if A.iniciativa else {"ok": True}
        return {"error": "desconocido"}

    def _leer_archivo(self, ruta, pregunta):
        import base64

        from sistema_win import resolver

        p = Path(ruta) if Path(ruta).is_absolute() else resolver(ruta, self.cfg.get("carpeta_uni"))
        if not p.exists():
            return {"error": f"no existe {p}"}
        ext = p.suffix.lower()
        if ext in (".pdf", ".png", ".jpg", ".jpeg", ".webp"):
            if p.stat().st_size > 18 * 2**20:
                return {"error": "el archivo es demasiado grande para leerlo entero"}
            mime = {".pdf": "application/pdf", ".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
            parte = {"inline_data": {"mime_type": mime, "data": base64.b64encode(p.read_bytes()).decode()}}
        else:
            try:
                from ubu import _texto_tabla

                texto = _texto_tabla(p) if ext in (".xlsx", ".xlsm", ".docx", ".ods", ".html", ".htm") else p.read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                return {"error": f"no puedo leerlo: {e}"}
            parte = {"text": f"CONTENIDO DE {p.name}:\n{texto[:60000]}"}
        r = self.g.generar(self._modelo_tarea("estudio"), {"contents": [{"role": "user", "parts": [parte, {"text":
            f"Responde en español, con precisión y solo con lo que hay en el archivo: {pregunta}"}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500}}, timeout=120)
        texto = " ".join(x.get("text", "") for x in r["candidates"][0]["content"]["parts"] if not x.get("thought")).strip()
        if self.ui and len(texto) > 300:
            self.ui.mensaje("wiko", texto)
        return {"archivo": str(p), "respuesta": texto}

    # ------------------------------------------------------------ universidad
    def _universidad(self, a):
        from ubu import UBU

        if not getattr(self, "ubu", None):
            self.ubu = UBU(self.cfg)
        u, q, asig = self.ubu, a.get("consulta"), a.get("asignatura") or ""
        if q == "pendientes":
            self.c.pendientes()
            return {"ok": True}
        if q == "notas_resumen":
            return u.resumen_notas()
        if q == "notas_en_archivos":
            if self.ui:
                self.ui.estado("pensando", "Buscando notas en los archivos de UBUVirtual…")
            return u.notas_en_archivos(asig or None, self.g, self._modelo_tarea("estudio"), self.cfg.get("carpeta_uni"))
        if not asig:
            return {"error": "¿de qué asignatura? Tiene: " + ", ".join(c["nombre"] for c in u.cursos())}
        if q == "calificaciones":
            return u.notas(asig)
        if q == "materiales":
            return u.materiales(asig)
        if q == "guia_docente":
            if self.ui:
                self.ui.estado("pensando", "Leyendo la guía docente…")
            return u.guia(asig, self.g, self._modelo_tarea("estudio"), a.get("pregunta"))
        return {"error": "consulta desconocida"}

    # ------------------------------------------------------------ modos, tareas, vigilancia, notificaciones, rendimiento
    def _sistema_wiko(self, nombre, a):
        A, c, trato = self.asistente, self.c, self.cfg.get("tratamiento", "señor")
        if A is None:
            return {"error": "no disponible"}
        if nombre == "cambiar_modo":
            n = A.modos.cambiar(a["modo"])
            c.decir(f"Modo {n} activado, {trato}.")
            return {"modo": a["modo"]}
        if nombre == "parada_emergencia":
            A.parada_emergencia()
            return {"estado": "tarea en marcha"}
        if nombre == "tarea_autonoma":
            if not A.tareas:
                return {"error": "el motor de tareas no está disponible"}
            t = A.tareas.lanzar(a["objetivo"], a.get("tipo", "general"))
            c.decir("Enseguida. Le aviso al terminar.")
            return {"estado": "tarea en marcha", "id": t.id}
        if nombre == "gestionar_tareas":
            if not A.tareas:
                return {"error": "el motor de tareas no está disponible"}
            acc = a.get("accion", "listar")
            if acc == "listar":
                return {"tareas": [t.resumen() for t in A.tareas.tareas[-6:]] or "no hay tareas"}
            if acc == "cancelar_todas":
                n = A.tareas.cancelar_todas()
                c.decir(f"Canceladas {n} tareas, {trato}.")
                return {"canceladas": n}
            t = getattr(A.tareas, acc)(a.get("id"))
            if not t:
                return {"error": f"no hay ninguna tarea que {acc}"}
            c.decir({"pausar": "Tarea en pausa", "reanudar": "Sigo con la tarea", "cancelar": "Tarea cancelada"}[acc] + f", {trato}.")
            return {"tarea": t.id, "estado": t.estado}
        if nombre == "supervision":
            if a.get("intervalo_s"):
                from funciones import guardar_config

                self.cfg["supervision_intervalo_s"] = max(10, int(a["intervalo_s"]))
                guardar_config({"supervision_intervalo_s": self.cfg["supervision_intervalo_s"]})
            A.gestor.activar("supervision", bool(a["activar"]))
            A.aplicar_modo(A.modos.actual, A.modos.ajustes())
            if a["activar"] and not A.modos.ajustes().get("supervision"):
                c.decir(f"La dejo activada, {trato}, pero en el modo {A.modos.actual} está en pausa.")
            else:
                c.decir(f"Supervisión {'activada: miraré la pantalla cada ' + str(A.supervisor.intervalo) + ' segundos' if a['activar'] else 'desactivada'}, {trato}.")
            return {"supervision": bool(a["activar"])}
        if nombre == "notificaciones":
            n, acc = A.notificador, a["accion"]
            if acc == "ultimas":
                return {"ultimas": list(n.historial)[-8:] or "ninguna"}
            cambios = {"no_molestar_on": {"no_molestar": True}, "no_molestar_off": {"no_molestar": False},
                       "activar": {"activas": True}, "desactivar": {"activas": False}}.get(acc)
            if cambios is None:
                if not a.get("categoria"):
                    return {"error": "falta la categoría"}
                cambios = {"categorias": {a["categoria"]: acc == "activar_categoria"}}
            n.ajustar(cambios)
            c.decir(f"Hecho, {trato}." if "categoria" not in acc else f"Hecho: avisos de {a['categoria']} {'activados' if 'activar' in acc and 'des' not in acc else 'desactivados'}, {trato}.")
            return {"ok": True}
        if nombre == "rendimiento":
            m = A.monitor
            if not m:
                return {"error": "medición no disponible"}
            ahora = m.muestra(con_gpu=True)
            return {"ahora": ahora, "ultima_hora": m.resumen(60),
                    "modulos_con_error": [x["nombre"] for x in A.gestor.informe() if x["estado"] == "error"],
                    "whisper_en_memoria": bool(getattr(getattr(A.oido, "whisper", None), "cargado", False))}
        if nombre == "modulo":
            A.gestor.activar(a["modulo"], bool(a["activar"]))
            A.modulo_cambiado(a["modulo"], bool(a["activar"]))
            A.aplicar_modo(A.modos.actual, A.modos.ajustes())
            c.decir(f"Módulo {a['modulo'].replace('_', ' ')} {'activado' if a['activar'] else 'desactivado'}, {trato}.")
            return {"ok": True}
        if nombre == "voz":
            from funciones import guardar_config

            acc, v = a["accion"], a.get("valor")
            if acc == "silenciar":
                A.voz.mudo = True
                return {"voz": "silenciada (respondo por escrito)"}
            if acc == "reactivar":
                A.voz.mudo = False
                c.decir(f"De vuelta, {trato}.")
                return {"ok": True}
            if acc == "volumen" and v is not None:
                self.cfg["volumen_voz"] = max(5, min(100, int(v)))
                guardar_config({"volumen_voz": self.cfg["volumen_voz"]})
            elif acc == "velocidad" and v is not None:
                self.cfg["velocidad_voz"] = f"{max(-50, min(50, int(v))):+d}%"
                guardar_config({"velocidad_voz": self.cfg["velocidad_voz"]})
            elif acc.startswith("nivel_"):
                nivel = acc.split("_", 1)[1]
                A.cambiar_ajuste("nivel_voz", nivel)
                A.voz.mudo = False
                c.decir({"silencioso": "Modo silencioso: le respondo por escrito.", "discreto": "Modo discreto.",
                         "normal": "Modo normal."}[nivel])
                return {"nivel_voz": nivel}
            elif acc in ("emocional_on", "emocional_off"):
                self.cfg["voz_emocional"] = acc == "emocional_on"
                guardar_config({"voz_emocional": self.cfg["voz_emocional"]})
            c.decir(f"Así sueno ahora, {trato}.")
            return {"ok": True}
        return {"error": "desconocido"}

    def _integracion(self, nombre, a):
        A, c, trato = self.asistente, self.c, self.cfg.get("tratamiento", "señor")
        I = A.integraciones if A else None
        if I is None:
            return {"error": "integraciones no disponibles"}
        if nombre == "github":
            if a["accion"] == "crear_incidencia":
                I._comprobar("github", "escribir")

                def hacer():
                    try:
                        I.github("crear_incidencia", a.get("repo", ""), a.get("titulo", ""), a.get("cuerpo", ""))
                        c.decir(f"Incidencia creada en GitHub, {trato}.")
                    except Exception as e:
                        c.decir(f"GitHub no me ha dejado, {trato}: {str(e)[:80]}.")

                c.extras.pedir_confirmacion(f"Voy a crear en {a.get('repo')} la incidencia «{a.get('titulo')}». ¿La creo, {trato}?", hacer)
                return {"estado": "esperando confirmación"}
            return I.github(a["accion"], a.get("repo", ""))
        if nombre == "home_assistant":
            if a["accion"] == "estados":
                return I.home_assistant_estados(a.get("buscar", ""))
            ent = a.get("entidad", "")
            if not ent:
                return {"error": "falta la entidad; usa estados con buscar para encontrarla"}
            servicio = {"encender": "turn_on", "apagar": "turn_off", "alternar": "toggle", "activar_escena": "turn_on"}[a["accion"]]
            r = I.home_assistant_servicio(ent, servicio)
            c.decir(f"Hecho, {trato}.")
            return r
        if nombre == "discord":
            if a["accion"] == "abrir":
                c.abrir("discord://")
                c.decir(f"Abriendo Discord, {trato}.")
                return {"ok": True}
            I._comprobar("discord", "publicar")
            msg = a.get("mensaje", "")
            if self.ui:
                self.ui.mensaje("sistema", f"Discord: «{msg}»")

            def publicar():
                try:
                    I.discord_publicar(msg)
                    c.decir(f"Publicado en Discord, {trato}.")
                except Exception as e:
                    c.decir(f"No he podido publicarlo, {trato}: {str(e)[:80]}.")

            c.extras.pedir_confirmacion(f"Voy a publicar en Discord: {msg}. ¿Lo publico, {trato}?", publicar)
            return {"estado": "esperando confirmación"}
        return {"error": "desconocido"}

    # ------------------------------------------------------------ memoria a largo plazo
    def _memoria(self, nombre, a):
        from memoria import buscar_conversaciones

        c, trato, m = self.c, self.cfg.get("tratamiento", "señor"), self.recuerdos
        if nombre == "recordar":
            r = m.recordar(a["texto"], a.get("categoria", "dato"))
            c.decir(f"Lo recordaré, {trato}.")
            if self.ui:
                self.ui.mensaje("sistema", f"🧠 Recuerdo {r['id']} ({r['categoria']}): {r['texto']}")
            return {"guardado": r["id"]}
        if nombre == "consultar_memoria":
            res = m.buscar(a.get("busqueda", ""), a.get("categoria"))
            return {"recuerdos": [f"[{r['id']}] ({r['categoria']}{', hecha' if r.get('hecho') else ''}) {r['texto']}" for r in res]
                    or "no hay recuerdos que coincidan"}
        if nombre == "editar_recuerdo":
            r = m.editar(a["id"], a.get("texto"), hecho=a.get("hecho"))
            c.decir(f"Anotado, {trato}." if a.get("hecho") else f"Recuerdo actualizado, {trato}.")
            return {"recuerdo": r["texto"]}
        if nombre == "olvidar":
            r = m.obtener(a["id"])
            if not r:
                return {"error": f"no tengo el recuerdo {a['id']}"}

            def hacer():
                m.borrar(r["id"])
                c.decir(f"Olvidado, {trato}.")

            c.extras.pedir_confirmacion(f"¿Olvido esto: {r['texto'].rstrip('.')}? ", hacer)
            return {"estado": "esperando confirmación"}
        if nombre == "buscar_conversaciones":
            return {"conversaciones": buscar_conversaciones(a["busqueda"]) or "no encuentro nada parecido"}
        return {"error": "desconocido"}

    def _spotify(self, a):
        ex, c, trato = self.c.extras, self.c, self.cfg.get("tratamiento", "señor")
        sp = ex._sp()
        accion = a["accion"]
        if not a.get("consulta"):  # Gemini a veces pone el artista o el estilo pero no la consulta → búsqueda vacía (400)
            a["consulta"] = a.get("artista") or a.get("estilo") or a.get("descripcion") or a.get("playlist") or ""
        if accion == "conectar":
            return ex.spotify_orden("conecta spotify") and {"ok": True}
        if not (sp.configurado and sp.conectado):
            c.abrir("spotify:")
            c.decir(f"Le abro Spotify, {trato}. Para controlarlo dígame: conecta Spotify.")
            return {"error": "Spotify no conectado"}
        if accion in ("me_gusta", "anadir_a_playlist"):
            if not sp.permisos_nuevos:
                c.decir(f"Para guardar canciones necesito un permiso nuevo de Spotify, {trato}. Dígame: conecta Spotify, y acepte.")
                return {"error": "faltan permisos, hay que reconectar"}
            try:
                if accion == "me_gusta":
                    sp.me_gusta()
                    it = sp.actual()
                    c.decir(f"Guardada en Me gusta{': ' + it['name'] if it else ''}, {trato}.")
                else:
                    lista, creada = sp.añadir_a_playlist(a.get("playlist") or a.get("consulta") or "Wiko")
                    c.decir(f"Añadida a {lista}{', que acabo de crear' if creada else ''}, {trato}.")
                return {"ok": True}
            except Exception as e:
                _log(f"spotify guardar: {e}")
                c.decir(f"No he podido guardarla, {trato}." + (" No suena nada ahora mismo." if "no suena" in str(e) else ""))
                return {"error": str(e)}
        if accion == "que_suena":
            s = sp.sonando()
            c.decir(f"Suena {s[0]}, de {s[1]}, {trato}." if s else f"Ahora mismo no suena nada, {trato}.")
            return {"sonando": s}
        if accion in ("pausa", "reanudar", "siguiente", "anterior"):
            try:
                sp.control({"pausa": "pausa", "reanudar": "sigue", "siguiente": "siguiente", "anterior": "anterior"}[accion])
            except Exception as e:
                _log(f"spotify {accion} por API: {e}; uso las teclas multimedia")
                import sistema_win as sw

                sw.tecla_multimedia({"pausa": "play_pausa", "reanudar": "play_pausa"}.get(accion, accion))
            from jarvis import ding

            ding()
            return {"ok": True}
        if accion == "volumen":
            try:
                sp.volumen(a.get("volumen", 50))
            except Exception as e:  # algunos dispositivos no dejan cambiar el volumen por la API
                _log(f"spotify volumen: {e}")
                return {"error": "Spotify no deja cambiar su volumen en este dispositivo",
                        "instruccion": "Ofrece cambiar el volumen general del ordenador con poner_volumen."}
            from jarvis import ding

            ding()
            return {"ok": True}
        tipo = a.get("tipo") or "cancion"
        q = (a.get("consulta") or a.get("artista") or a.get("descripcion") or ", ".join(a.get("artistas") or [])).strip()
        if tipo == "lo_que_sonaba":
            sp.control("sigue")
            from jarvis import ding

            ding()
            return {"ok": True}
        if tipo == "cancion" and not q and getattr(self, "ultima_reconocida", None):
            sp.reproducir(c.abrir, uris=[self.ultima_reconocida])
            return {"ok": True}
        if tipo == "dj":
            ex.spotify_orden("pon el dj")
            return {"ok": True}
        try:
            return self._poner_musica(sp, tipo, q, a)
        except Exception as e:
            _log(f"spotify: {e}")
            return {"error": f"Spotify no ha dejado reproducir: {str(e)[:120]}",
                    "instruccion": "Díselo en una frase. Si dice que no hay dispositivo, que abra Spotify en el PC."}

    def _cerrar_programa(self, nombre, forzar=False):
        """Cierra como la X (WM_CLOSE a sus ventanas); si sigue abierto, pide permiso para forzarlo."""
        import sistema_win as sw

        trato = self.cfg.get("tratamiento", "señor")
        n = re.sub(r"\s+", "", nombre.lower()).replace("launcher", "")
        alias = {"lol": ["league", "riotclient"], "leagueoflegends": ["league", "riotclient"], "league": ["league", "riotclient"],
                 "riot": ["riotclient", "league"], "riotclient": ["riotclient", "league"], "clientederiot": ["riotclient", "league"],
                 "valorant": ["valorant", "riotclient"], "epicgames": ["epicgames"], "epic": ["epicgames"], "steam": ["steam"],
                 "discord": ["discord"], "chrome": ["chrome"], "googlechrome": ["chrome"], "edge": ["msedge"], "word": ["winword"],
                 "excel": ["excel"], "powerpoint": ["powerpnt"], "spotify": ["spotify"], "whatsapp": ["whatsapp"],
                 "blitz": ["blitz"]}
        claves = alias.get(n, [n])
        clave = claves[0]

        def coincide(nombre_proceso, titulo=""):
            np_ = re.sub(r"[\s._-]", "", (nombre_proceso or "").lower())
            t = re.sub(r"\s", "", (titulo or "").lower())
            return any(k in np_ or (len(k) > 3 and k in t) for k in claves)

        procs = [p for p in sw.nombres_procesos() if coincide(p)]
        if not procs and not [v for v in sw.ventanas() if coincide(v[2], v[1])]:
            self.c.decir(f"No veo {nombre} abierto, {trato}.")
            return {"error": f"{nombre} no está abierto"}
        if forzar:
            r = {"cerrados": 0}
            for p in dict.fromkeys(procs or [clave]):
                try:
                    r["cerrados"] += sw.terminar_procesos(p).get("cerrados", 0)
                except LookupError:
                    pass
            self.c.decir(f"{nombre.capitalize()} cerrado, {trato}.")
            return r
        cerradas = sw.cerrar_ventanas_de(coincide)
        time.sleep(2.5)
        siguen = [p for p in sw.nombres_procesos() if coincide(p)]
        if cerradas and not siguen:
            self.c.decir(f"{nombre.capitalize()} cerrado, {trato}.")
            return {"cerrado": nombre}

        def forzado():
            try:
                for p in dict.fromkeys(siguen or procs or [clave]):
                    try:
                        sw.terminar_procesos(p)
                    except LookupError:
                        pass
                self.c.decir(f"Cerrado del todo, {trato}.")
            except Exception as e:
                self.c.decir(f"No he podido: {e}.")

        self.c.extras.pedir_confirmacion(
            (f"He cerrado su ventana, pero {nombre} sigue en segundo plano. ¿Lo cierro del todo?" if cerradas
             else f"{nombre.capitalize()} no tiene ventana que cerrar. ¿Fuerzo el cierre?"), forzado)
        return {"estado": "esperando confirmación para forzar"}

    def _recordatorios(self, a):
        ex, trato = self.c.extras, self.cfg.get("tratamiento", "señor")
        items = ex.plan.lista("recordatorio")
        if not items:
            self.c.decir(f"No tiene recordatorios pendientes, {trato}.")
            return {"recordatorios": []}

        def cuando(d):
            dt = datetime.fromtimestamp(d["cuando"])
            return ("mañana " if dt.date() > datetime.now().date() else "") + f"a las {dt.hour}:{dt.minute:02d}"

        if a["accion"] == "listar":
            propios = [d for d in items if not re.match(r"(mañana a las|dentro de (3 horas|una hora))", d["texto"], re.I)]
            uni = len(items) - len(propios)
            partes = [f"{d['texto']}, {cuando(d)}" for d in propios[:3]]
            frase = (f"Tiene {len(propios)} recordatorio{'s' if len(propios) != 1 else ''}" + (": " + "; ".join(partes) if partes else "")
                     + ("" if len(propios) <= 3 else ", y más en la ventana") + ".")
            if uni:
                frase += f" Además, {uni} avisos de entregas de la universidad."
            self.c.decir(frase if propios else (f"No tiene recordatorios suyos, {trato}." + (f" Sí {uni} avisos de entregas." if uni else "")))
            if self.ui:
                self.ui.mensaje("sistema", "⏰ Recordatorios:\n" + "\n".join(f"• {cuando(d)}: {d['texto']}" for d in items))
            return {"recordatorios": [{"texto": d["texto"], "cuando": cuando(d)} for d in items]}
        from comunicacion import parecido

        cual = (a.get("cual") or "").strip()
        if cual.lower() in ("todos", "todo"):
            elegidos = items
        elif cual:
            hm = re.search(r"(\d{1,2})(?::(\d{2}))?", cual)
            elegidos = [d for d in items if parecido(d["texto"], cual) >= 0.5 or cual.lower() in d["texto"].lower()
                        or (hm and datetime.fromtimestamp(d["cuando"]).hour == int(hm.group(1))
                            and datetime.fromtimestamp(d["cuando"]).minute == int(hm.group(2) or 0))]
        else:
            elegidos = items[-1:]  # el último que se pidió
        if not elegidos:
            return {"error": "no encuentro ese recordatorio", "hay": [d["texto"] + " " + cuando(d) for d in items]}
        if a["accion"] == "borrar":
            for d in elegidos:
                ex.plan.quitar(d)
            self.c.decir(f"Quitado{'s' if len(elegidos) > 1 else ''}, {trato}.")
            return {"borrados": len(elegidos)}
        if not a.get("hora"):
            return {"falta": "hora nueva"}
        from datetime import timedelta

        h, m = (int(x) for x in a["hora"].split(":")[:2])
        for d in elegidos[:1] if len(elegidos) > 1 and cual.lower() not in ("todos", "todo") else elegidos:
            viejo = datetime.fromtimestamp(d["cuando"])
            dt = viejo.replace(hour=h, minute=m)
            if a.get("dia") == "hoy":
                dt = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
            elif a.get("dia") == "mañana":
                dt = (datetime.now() + timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)
            if dt <= datetime.now():
                dt += timedelta(days=1)
            ex.plan.quitar(d)
            ex.plan.añadir(dt, d["texto"], "recordatorio")
            self.c.decir(f"Cambiado: {d['texto']}, {cuando({'cuando': dt.timestamp()})}.")
        return {"ok": True}

    def _poner_musica(self, sp, tipo, q, a):
        """Reproduce exactamente lo pedido. Nunca pone 'cualquier cosa': si no lo encuentra, lo dice."""
        c = self.c
        if tipo == "cancion":
            t = sp.cancion(q, a.get("artista", "")) or sp.cancion(q)
            if not t:
                return {"error": f"no encuentro la canción «{q}» en Spotify"}
            sp.reproducir(c.abrir, uris=[t["uri"]])
            c.decir(f"{t['name']}, de {t['artists'][0]['name']}.")
            return {"sonando": f"{t['name']} - {t['artists'][0]['name']}"}
        if tipo == "artista":
            ar = sp.artista(q)
            if not ar:
                return {"error": f"no encuentro al artista «{q}» en Spotify"}
            sp.reproducir(c.abrir, contexto=ar["uri"])
            c.decir(f"Poniendo a {ar['name']}.")
            return {"sonando": ar["name"]}
        if tipo == "varios_artistas":
            nombres = a.get("artistas") or [x.strip() for x in re.split(r",| y ", q) if x.strip()]
            listas, faltan = [], []
            for n in nombres[:8]:
                ar = sp.artista(n)
                (listas.append(sp.canciones_de(ar, 6)) if ar else faltan.append(n))
            uris = [u for grupo in zip(*[l + [None] * (6 - len(l)) for l in listas]) for u in grupo if u] if listas else []
            if not uris:
                return {"error": "no encuentro a esos artistas en Spotify"}
            sp.reproducir(c.abrir, uris=uris)
            c.decir("Mezcla de " + ", ".join(n for n in nombres if n not in faltan) + "." + (f" No encuentro a {', '.join(faltan)}." if faltan else ""))
            return {"canciones": len(uris), "no_encontrados": faltan}
        if tipo == "album":
            res = [x for x in sp.buscar(q, "album", 5).get("albums", {}).get("items", []) if x]
            from spotify import _clave, _parecido

            res.sort(key=lambda x: -_parecido(_clave(x["name"] + " " + x["artists"][0]["name"]), _clave(q)))
            if not res:
                return {"error": f"no encuentro el disco «{q}»"}
            sp.reproducir(c.abrir, contexto=res[0]["uri"])
            c.decir(f"Disco {res[0]['name']}, de {res[0]['artists'][0]['name']}.")
            return {"sonando": res[0]["name"]}
        if tipo == "playlist":
            pl = sp.mi_playlist(q)
            if not pl:
                pl = sp.playlist_publica(q)
            if pl:
                try:
                    sp.reproducir(c.abrir, contexto=pl["uri"])
                    c.decir(f"Lista {pl['name'].strip()}.")
                    return {"sonando": pl["name"]}
                except Exception as e:
                    _log(f"playlist {pl.get('name')}: {e}")
            tipo, a = "estilo", {**a, "descripcion": a.get("descripcion") or q}  # sin lista buena: se eligen canciones que encajen
        if tipo == "estilo":
            desc = a.get("descripcion") or q
            if self.ui:
                self.ui.estado("pensando", "Eligiendo canciones…")
            try:
                pistas = sp.lista_de_canciones(self._canciones_para(desc))
            except Exception as e:  # sin IA (cupo agotado): se buscan canciones en Spotify con esas palabras
                _log(f"lista de canciones con IA falló ({str(e)[:80]}); busco en Spotify")
                pistas = []
            if len(pistas) < 3:
                pistas = sp.canciones_por_busqueda(desc)
            if len(pistas) < 3:
                return {"error": f"no he encontrado suficientes canciones de «{desc}» en Spotify"}
            sp.reproducir(c.abrir, uris=[t["uri"] for t in pistas[:40]])
            p0 = pistas[0]
            c.decir(f"{len(pistas)} canciones. Empieza {p0['name']}, de {p0['artists'][0]['name']}.")
            if self.ui:
                self.ui.mensaje("sistema", "🎵 " + desc + ":\n" + "\n".join(f"• {t['name']} — {t['artists'][0]['name']}" for t in pistas[:40]))
            return {"canciones": len(pistas)}
        return {"error": "tipo de música desconocido"}

    def _canciones_para(self, descripcion, n=30):
        """Gemini propone canciones REALES que encajan (con búsqueda en Google si pide éxitos actuales)."""
        actual = bool(re.search(r"(exito|éxito|top|actual|ahora|nuev|de moda|este año|202\d|lo que suena|mas escuchad|más escuchad|tendencia)",
                                descripcion.lower()))
        prompt = (f"Lista {n} canciones REALES que existan en Spotify y encajen exactamente con: «{descripcion}». Variedad de artistas "
                  "(máximo 3 por artista), las más conocidas primero. Si es un país o época, que sean de ese país y esa época. "
                  "Formato: una por línea, 'Título — Artista principal', sin numerar ni comentar.")
        cuerpo = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.4}}
        if actual:
            cuerpo["tools"] = [{"google_search": {}}]
            prompt_extra = f" Hoy es {datetime.now():%d/%m/%Y}: busca las listas de éxitos actuales (p. ej. Spotify/PROMUSICAE España)."
            cuerpo["contents"][0]["parts"][0]["text"] += prompt_extra
        r = self.g.generar(self._modelo(), cuerpo, timeout=60)
        texto = " ".join(x.get("text", "") for x in r["candidates"][0]["content"]["parts"] if not x.get("thought"))
        pares = []
        for linea in texto.splitlines():
            linea = re.sub(r"^\s*(\d+[.)-]|[-*•])\s*", "", linea).strip().strip('"')
            m = re.match(r"(.+?)\s+[—–-]\s+(.+)", linea)
            if m and len(m.group(1)) < 80:
                pares.append((m.group(1).strip(' "*'), re.split(r",| feat| ft\.| &| y ", m.group(2))[0].strip(' "*')))
        return pares[:n]

    def anotar(self, nota):
        """Algo que ha pasado fuera del turno (p. ej. tras un 'sí'): la IA lo sabrá en la siguiente frase."""
        self.notas = (getattr(self, "notas", []) + [nota[:600]])[-5:]

    def _resumir(self, pregunta, datos):
        cuerpo = {"contents": [{"role": "user", "parts": [{"text": f"{pregunta}\n\nDatos:\n{datos[:6000]}\n\nResponde en español en una o "
                                                                    "dos frases habladas, sin listas ni símbolos."}]}],
                  "generationConfig": {"temperature": 0.2, "maxOutputTokens": 200, "thinkingConfig": {"thinkingLevel": "minimal"}}}
        r = self.g.generar(self._modelo(), cuerpo, timeout=20)
        return " ".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()

    def _powershell(self, comando, explicacion):
        import subprocess

        prohibido = re.compile(r"(remove-item|\brm\b|\bdel\b|format-|rmdir|erase|set-executionpolicy|reg\s+delete|bcdedit|"
                               r"diskpart|cipher\s+/w|invoke-webrequest.*\|\s*iex|iex\s*\(|downloadstring|disable-|stop-computer|restart-computer)", re.I)
        trato = self.cfg.get("tratamiento", "señor")
        if prohibido.search(comando):
            self.c.decir(f"Ese comando podría ser peligroso, {trato}; prefiero no ejecutarlo.")
            return {"error": "bloqueado por seguridad"}
        if self.ui:
            self.ui.mensaje("sistema", f"Comando propuesto: {comando}")

        def hacer():
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-Command", comando], capture_output=True, text=True,
                                   timeout=60, creationflags=0x08000000)
                salida = (r.stdout or r.stderr or "").strip()
                if self.ui and salida:
                    self.ui.mensaje("sistema", salida[:1500])
                self.anotar(f"Ya ejecutaste el comando «{comando}» ({explicacion}); salida: {salida[:500] or 'sin salida'}. No lo repitas.")
                try:
                    dicho = self._resumir(f"El usuario quería: {explicacion}. Explícale qué ha salido.", salida) if salida else ""
                except Exception:
                    dicho = ""
                self.c.decir(dicho or (f"Hecho, {trato}." + (" Le dejo el resultado en la ventana." if salida else "")))
            except Exception as e:
                self.c.decir(f"El comando ha fallado, {trato}.")
                _log(f"powershell: {e}")

        self.c.extras.pedir_confirmacion(f"Para eso ejecutaría un comando que {explicacion.rstrip('.')}. ¿Lo hago, {trato}?", hacer)
        return {"estado": "esperando confirmación"}

    # ------------------------------------------------------------ comunicación, música, estudio, búsqueda
    def _whatsapp(self, contacto, mensaje, exacto=False):
        """Busca a la persona (agenda + WhatsApp), pregunta si hay varias parecidas, comprueba el chat en pantalla y
        SOLO envía tras confirmar destinatario y mensaje (y tras volver a comprobar el chat)."""
        from comunicacion import Agenda, WhatsApp, parecido

        wa = WhatsApp(self.g, self._modelo(), self.c.abrir, ui=self.ui)
        if _n(contacto) in ("mi", "mí", "yo", "mi mismo", "mi chat", "conmigo", "tu", "tú"):
            contacto = self.cfg.get("nombre_usuario", "Benjamin Garcia Paz")
        agenda = Agenda()
        en_agenda = agenda.parecidos(contacto)
        exactos = [k for k, _ in en_agenda if parecido(k, contacto) >= 0.99]
        fuertes = [k for k, _ in en_agenda if parecido(k, contacto) >= 0.85]
        # de la agenda solo se coge solo si coincide claramente; los parecidos a medias se preguntan
        elegido = exactos[0] if exactos else (fuertes[0] if len(fuertes) == 1 else None)
        if not elegido and len(fuertes) > 1 and not exacto:
            return {"estado": "elige", "candidatos_agenda": fuertes[:6],
                    "instruccion": "Pregunta al usuario a cuál de estos se refiere y vuelve a llamar con el nombre exacto y exacto=true."}
        dudosos_agenda = [] if elegido or exacto else [k for k, _ in en_agenda[:4]]
        datos = agenda.c.get(elegido, {}) if elegido else {}
        try:
            if datos.get("telefono"):
                nombre_chat = wa.abrir_por_telefono(datos["telefono"], elegido)
                if parecido(nombre_chat, elegido) < 0.6:
                    nombre_chat = f"{nombre_chat} (el número de {elegido})"
            else:
                consulta = datos.get("whatsapp") or contacto
                resultados = wa.buscar(consulta)
                if not resultados:
                    return {"error": f"no aparece nadie como «{consulta}» en WhatsApp",
                            "instruccion": "Díselo y pregunta cómo lo tiene guardado o su número."}
                puntuados = sorted(((parecido(r["nombre"], consulta), r) for r in resultados), key=lambda x: -x[0])
                iguales = [r for p, r in puntuados if p >= 0.99]
                buenos = [r for p, r in puntuados if p >= 0.6]
                if len(iguales) == 1:
                    elegido_wa = iguales[0]
                elif len(buenos) == 1 and (exacto or len(resultados) == 1):
                    elegido_wa = buenos[0]
                else:
                    import pyautogui

                    pyautogui.press("esc")  # no deja nada abierto ni escrito
                    return {"estado": "elige", "candidatos_whatsapp": [r["nombre"] for _, r in puntuados[:6]],
                            "tambien_en_agenda": dudosos_agenda or None,
                            "instruccion": "Hay varios chats parecidos (o ninguno claro). Pregunta al usuario cuál es, leyendo los nombres, "
                                           "y vuelve a llamar con el nombre EXACTO elegido y exacto=true."}
                nombre_chat = wa.abrir_chat(elegido_wa, consulta)
            wa.escribir(mensaje)
        except Exception as e:
            _log(f"whatsapp: {e}")
            return {"error": str(e), "instruccion": "No se ha escrito nada. Explícaselo en una frase."}
        if self.ui:
            self.ui.mensaje("sistema", f"WhatsApp → {nombre_chat}\n«{mensaje}»")

        def enviar():
            try:
                destino = wa.enviar()
                self.c.decir(f"Enviado a {destino}.")
                if not datos.get("telefono") and not agenda.c.get(_n(nombre_chat)):
                    agenda.c.setdefault(_n(contacto), {})["whatsapp"] = nombre_chat  # la próxima vez va directo
                    agenda.guardar(_n(contacto))
            except Exception as e:
                self.c.decir(f"No lo he enviado: {e}.")

        self.c.extras.pedir_confirmacion(f"Para {nombre_chat}: «{mensaje}». ¿Lo envío?", enviar)
        return {"estado": "esperando confirmación", "chat_verificado": nombre_chat}

    def _email(self, destinatario, asunto, cuerpo):
        from comunicacion import enviar_email_pendiente, preparar_email

        trato = self.cfg.get("tratamiento", "señor")
        para = destinatario.strip()
        if "@" not in para:
            ag = Agenda()
            con_correo = [(k, v) for k, v in ag.parecidos(para) if v.get("email")]
            if len(con_correo) > 1 and not any(_n(k) == _n(para) for k, _ in con_correo):
                return {"estado": "elige", "candidatos": [f"{k} ({v['email']})" for k, v in con_correo[:6]],
                        "instruccion": "Pregunta a cuál de estos se refiere y vuelve a llamar con el nombre exacto."}
            n, d = ag.buscar(para)
            if not d.get("email"):
                self.c.decir(f"No tengo el correo de {destinatario}, {trato}. ¿Cuál es?")
                return {"error": f"falta el correo de {destinatario}"}
            para = d["email"]
        if self.ui:
            self.ui.mensaje("sistema", f"Correo para {para}\nAsunto: {asunto}\n\n{cuerpo}")
        preparar_email(para, asunto, cuerpo, self.c.abrir)

        def enviar():
            enviar_email_pendiente()
            self.c.decir(f"Correo enviado, {trato}.")

        self.c.extras.pedir_confirmacion(f"Correo para {para}, asunto «{asunto}». Lo tiene en pantalla. ¿Lo envío?", enviar)
        return {"estado": "escrito, esperando confirmación"}

    def _reconocer(self):
        from comunicacion import grabar, reconocer_cancion

        trato = self.cfg.get("tratamiento", "señor")
        sp = self.c.extras._sp()
        # si suena en su propio Spotify, no hace falta escuchar
        try:
            if sp.configurado and sp.conectado:
                s = sp.sonando()
                if s:
                    self.c.decir(f"En su Spotify suena {s[0]}, de {s[1]}, {trato}.")
                    return {"titulo": s[0], "artista": s[1]}
        except Exception:
            pass
        oido = getattr(self.c, "oido", None)
        self.c.decir(f"Escuchando, {trato}…")
        if oido:
            oido.pausado.set()
        try:
            wav = grabar(10, getattr(oido, "dispositivo", None))
        finally:
            if oido:
                oido.pausado.clear()
        res = reconocer_cancion(self.g, self.g.elegir(PREFERENCIA_VISION, self.cfg.get("gemini_modelo_vision", "auto")), wav)
        if not res.get("titulo"):
            self.c.decir(f"No consigo reconocerla, {trato}. Acerque el micrófono a la música y vuelva a probar.")
            return {"titulo": None}
        # comprobar con Spotify
        titulo, artista = res["titulo"], res.get("artista", "")
        try:
            if sp.configurado and sp.conectado:
                t = (sp.buscar(f"{titulo} {artista}", "track", 1).get("tracks", {}).get("items") or [None])[0]
                if t:
                    titulo, artista = t["name"], t["artists"][0]["name"]
                    self.ultima_reconocida = t["uri"]
        except Exception:
            pass
        self.c.decir(f"Es {titulo}, de {artista}, {trato}." + (" ¿Se la pongo o la guardo en Me gusta?" if getattr(self, "ultima_reconocida", None) else ""))
        return {"titulo": titulo, "artista": artista, "uri": getattr(self, "ultima_reconocida", None)}

    def _estudiar(self, a):
        import base64

        trato = self.cfg.get("tratamiento", "señor")
        c = self.c
        carpeta = self.mapa_asig.get(a.get("asignatura") or "")
        que = a.get("que")
        pdf = None
        if que == "tema" and carpeta and a.get("tema"):
            pdf = c.buscar_tema(carpeta, int(a["tema"]))
        elif que == "apuntes" and carpeta:
            pdf = c.buscar_apuntes(carpeta)
        else:
            pdf = getattr(c, "ultimo_archivo", None)
        if pdf and Path(pdf).is_dir():
            return {"error": "no hay apuntes en un solo archivo, sino temas sueltos",
                    "instruccion": "Pregunta qué tema quiere y vuelve a llamar con que=tema."}
        if not pdf or not Path(pdf).is_file():
            c.decir(f"No encuentro ese documento, {trato}.")
            return {"error": "no encontrado"}
        datos = Path(pdf).read_bytes()
        if len(datos) > 19_000_000:
            c.decir(f"Ese PDF es demasiado grande para leerlo entero, {trato}.")
            return {"error": "demasiado grande"}
        tipo = "application/pdf" if str(pdf).lower().endswith(".pdf") else "text/plain"
        if self.ui:
            self.ui.estado("pensando", f"Leyendo {Path(pdf).name}…")
        cuerpo = {
            "systemInstruction": {"parts": [{"text": (
                "Eres el profesor particular de Benjamin (Ingeniería de la Salud, UBU). Te paso el documento de clase. "
                "Responde en español de España, basándote en el documento. Formato: primero, entre <voz> y </voz>, un "
                "resumen hablado de 1-3 frases (sin listas); después, el desarrollo completo para leer en pantalla "
                "(puedes usar listas, esquemas y preguntas con sus respuestas al final).")}]},
            "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": tipo, "data": base64.b64encode(datos).decode()}},
                                                     {"text": a.get("peticion", "Explícame lo más importante")}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 4000, "thinkingConfig": {"thinkingLevel": "low"}},
        }
        r = self.g.generar(self._modelo_tarea("estudio"), cuerpo, timeout=150)
        texto = " ".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
        m = re.search(r"<voz>(.*?)</voz>", texto, re.S)
        voz = m.group(1).strip() if m else texto.split("\n")[0][:300]
        detalle = re.sub(r"<voz>.*?</voz>", "", texto, flags=re.S).strip()
        if self.ui and detalle:
            self.ui.mensaje("wiko", detalle)
        c.decir(voz + (f" Le dejo el resto en la ventana, {trato}." if detalle and self.ui else ""))
        return {"ok": True, "documento": Path(pdf).name}

    def _buscar_respuesta(self, pregunta):
        trato = self.cfg.get("tratamiento", "señor")
        cuerpo = {
            "systemInstruction": {"parts": [{"text": "Responde en español de España en 1-3 frases habladas, sin listas ni URLs. "
                                                     f"Hoy es {datetime.now():%d/%m/%Y}. El usuario vive en Burgos."}]},
            "contents": [{"role": "user", "parts": [{"text": pregunta}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 500},
        }
        texto, error = "", ""
        modelos = [self._modelo()]  # si se agota, Gemini.generar ya prueba otra clave y otros modelos
        for m in modelos:
            try:
                r = self.g.generar(m, cuerpo, timeout=40)
                texto = " ".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
                if texto:
                    break
            except Exception as e:
                error = str(e)
                _log(f"búsqueda con {m}: {error[:120]}")
                if "429" not in error and "503" not in error:
                    break
        if not texto:
            texto = self._buscar_sin_google(pregunta)  # plan B: resultados de DuckDuckGo resumidos
        if not texto and "429" in error:
            texto = f"He gastado las búsquedas gratis de Google por ahora, {trato}. Vuelva a probar en un rato."
        self.c.decir(texto or f"No he encontrado nada fiable, {trato}.")
        return {"respuesta": texto}

    def _buscar_sin_google(self, pregunta):
        """Plan B cuando se acaban las búsquedas de Google: fragmentos de DuckDuckGo o Bing resumidos; si nada, respuesta
        con lo que sabe la IA avisando de que puede no estar al día."""
        import html as _html

        import requests

        h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
             "Accept-Language": "es-ES,es;q=0.9"}
        claves = set(re.findall(r"\w{4,}", _n(pregunta)))
        textos = []
        fuentes = [
            ("https://lite.duckduckgo.com/lite/", {"q": pregunta, "kl": "es-es"}, r"class=.result-snippet.[^>]*>(.*?)</td>"),
            ("https://www.bing.com/search", {"q": pregunta, "setlang": "es", "cc": "es"}, r'<li class="b_algo"(.*?)</li>'),
        ]
        for url, params, patron in fuentes:
            try:
                r = requests.get(url, params=params, headers=h, timeout=8)
                trozos = [re.sub(r"\s+", " ", _html.unescape(re.sub(r"<.*?>", " ", t))).strip()[:400]
                          for t in re.findall(patron, r.text, re.S)][:8]
                utiles = [t for t in trozos if len(claves & set(re.findall(r"\w{4,}", _n(t)))) >= max(1, len(claves) // 3)]
                if utiles:
                    textos = utiles
                    break
            except Exception as e:
                _log(f"búsqueda alternativa {url}: {e}")
        if textos:
            instr = ("Responde en español de España en 1-3 frases habladas, sin listas ni URLs, solo con lo que digan estos resultados. "
                     f"Si no lo dicen, di que no está claro. Hoy es {datetime.now():%d/%m/%Y}.")
            contenido = f"Pregunta: {pregunta}\n\nResultados:\n- " + "\n- ".join(textos)
        else:
            instr = ("Responde en español de España en 1-3 frases habladas con lo que sepas. Empieza con 'Sin poder buscar ahora, "
                     "por lo que sé,'. Si es algo que cambia (resultados, precios, horarios), dilo claro y no inventes datos.")
            contenido = pregunta
        cuerpo = {"systemInstruction": {"parts": [{"text": instr}]}, "contents": [{"role": "user", "parts": [{"text": contenido}]}],
                  "generationConfig": {"temperature": 0.2, "maxOutputTokens": 300, "thinkingConfig": {"thinkingLevel": "minimal"}}}
        try:
            r = self.g.generar(self._modelo(), cuerpo, timeout=25)
            return " ".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
        except Exception as e:
            _log(f"resumen búsqueda: {str(e)[:120]}")
            return ""
