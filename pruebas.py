"""Pruebas automáticas de Wiko (sin micrófono, sin internet y sin tocar nada del ordenador).
Uso:  venv\\Scripts\\python pruebas.py      -> dice qué funciona y qué no."""
import json
import sys
import tempfile
import threading
import time
import traceback
import types
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
TMP = Path(tempfile.mkdtemp(prefix="wiko_pruebas_"))
RESULTADOS = []


def prueba(f):
    try:
        f()
        RESULTADOS.append((f.__name__, None))
    except Exception:
        RESULTADOS.append((f.__name__, traceback.format_exc(limit=3)))
    return f


class Dichos(list):
    def __call__(self, t):
        self.append(t)


def _plan():
    import funciones

    pl = funciones.Planificador.__new__(funciones.Planificador)
    pl.lock, pl.items, pl.ruta, pl.despertar = threading.Lock(), [], TMP / "rec.json", threading.Event()
    return pl


def _cerebro():
    import cerebro

    dichos = Dichos()
    c = types.SimpleNamespace(decir=dichos, abrir=lambda x: dichos.append(f"abrir {x}"), ultimo_archivo=None,
                              extras=types.SimpleNamespace(plan=_plan(), pedir_confirmacion=lambda p, a, **k: dichos.append("¿" + p)))
    cb = cerebro.Cerebro.__new__(cerebro.Cerebro)
    cb.c, cb.cfg, cb.ui, cb.historial = c, {}, None, []
    return cb, dichos


# ------------------------------------------------------------------ órdenes y entendimiento
@prueba
def ordenes_rapidas():
    from jarvis import norm, orden_rapida

    assert orden_rapida(norm("Pausa")) == ("spotify", {"accion": "pausa"})
    assert orden_rapida(norm("Wiko, pasa la canción")) == ("spotify", {"accion": "siguiente"})
    assert orden_rapida(norm("pon el volumen al 40")) == ("poner_volumen", {"nivel": 40})
    assert orden_rapida(norm("qué hora es")) == ("hora", {})
    assert orden_rapida(norm("pon música española de los 60")) is None


@prueba
def herramientas_validas():
    import cerebro

    d = cerebro.declaraciones({})
    nombres = [x["name"] for x in d]
    assert len(nombres) == len(set(nombres)), "herramientas repetidas"
    json.dumps(d)
    todas = set(nombres)
    for grupo in [cerebro.HERR_SIEMPRE] + [g for _, g in cerebro.HERR_GRUPOS]:
        assert grupo <= todas, f"grupo con herramientas que no existen: {grupo - todas}"


@prueba
def herramientas_por_tema():
    cb, _ = _cerebro()
    assert "enviar_whatsapp" in cb._herramientas_para("mándale un whatsapp a Beñat")
    assert "calcular_nota" in cb._herramientas_para("qué necesito en el final de bases")
    assert "enviar_whatsapp" not in cb._herramientas_para("pon música de los 60")


@prueba
def filtros_de_seguridad():
    import cerebro

    assert cerebro.IGNORAR.search("[ignorar]") and cerebro.IGNORAR.search("(ignorar)")
    assert not cerebro.IGNORAR.search("Hecho")
    assert cerebro.ENVIAR_A_MANO.search("pulsa la tecla enter en whatsapp para enviar")
    assert not cerebro.ENVIAR_A_MANO.search("haz clic en el primer video")


# ------------------------------------------------------------------ música
@prueba
def spotify_playlists_con_emoji():
    import spotify

    sp = spotify.Spotify.__new__(spotify.Spotify)
    sp.mis_playlists = lambda: [{"name": "😗", "uri": "a"}, {"name": "verano 24", "uri": "b"}]
    assert sp.mi_playlist("radio de gta v") is None, "la lista de emojis no debe coincidir con todo"
    assert sp.mi_playlist("verano 24")["uri"] == "b"


@prueba
def musica_por_tipos():
    cb, dichos = _cerebro()

    class SP:
        def cancion(s, t, a=""): return None if t == "nada" else {"uri": "u", "name": t, "artists": [{"name": a or "X"}]}
        def artista(s, n): return {"name": n, "uri": "art:" + n, "id": n}
        def canciones_de(s, a, n=6): return [f"{a['id']}{i}" for i in range(3)]
        def mi_playlist(s, n): return None
        def playlist_publica(s, n): return None
        def lista_de_canciones(s, p): return [{"uri": f"t{i}", "name": t, "artists": [{"name": a}]} for i, (t, a) in enumerate(p)]
        def reproducir(s, abrir, uris=None, contexto=None): dichos.append(("PLAY", contexto or tuple(uris)))

    cb._canciones_para = lambda d, n=30: [("Black is Black", "Los Bravos"), ("Yo soy aquél", "Raphael"), ("Eres tú", "Mocedades")]
    assert cb._poner_musica(SP(), "artista", "Lucho RK", {})["sonando"] == "Lucho RK"
    assert cb._poner_musica(SP(), "varios_artistas", "", {"artistas": ["Quevedo", "Lucho RK"]})["canciones"] == 6
    assert cb._poner_musica(SP(), "estilo", "", {"descripcion": "española de los 60"})["canciones"] == 3
    assert "error" in cb._poner_musica(SP(), "cancion", "nada", {})


@prueba
def lista_de_canciones_de_la_ia():
    cb, _ = _cerebro()

    class G:
        def generar(self, m, c, timeout=0):
            return {"candidates": [{"content": {"parts": [{"text": "1. Black is Black — Los Bravos\n- Yo soy aquél - Raphael\nNo es canción"}]}}]}

    cb.g, cb._modelo = G(), lambda: "x"
    assert cb._canciones_para("española de los 60") == [("Black is Black", "Los Bravos"), ("Yo soy aquél", "Raphael")]


# ------------------------------------------------------------------ contactos y mensajes
@prueba
def parecido_de_nombres():
    from comunicacion import parecido

    assert parecido("Beñat", "Beñat Ayestaran") >= 0.6
    assert parecido("benjamin garcia paz", "Benjamín García Paz (Tú)") >= 0.99
    assert parecido("Garcia", "Familia G") < 0.6


# ------------------------------------------------------------------ recordatorios, avisos, novedades
@prueba
def recordatorios_editar():
    cb, dichos = _cerebro()
    pl = cb.c.extras.plan
    pl.añadir(datetime.now() + timedelta(hours=20), "Limpiar el consultorio", "recordatorio")
    pl.añadir(datetime.now() + timedelta(hours=21), "Llamar a Beñat", "recordatorio")
    cb._recordatorios({"accion": "cambiar_hora", "cual": "consultorio", "hora": "09:00", "dia": "mañana"})
    assert any(datetime.fromtimestamp(d["cuando"]).hour == 9 for d in pl.lista())
    cb._recordatorios({"accion": "borrar", "cual": "beñat"})
    assert [d["texto"] for d in pl.lista()] == ["Limpiar el consultorio"]


@prueba
def avisos_de_entregas():
    import avisos

    avisos.HECHOS = TMP / "avisos.json"
    t = int(time.time())
    avisos.eventos_ubu = lambda dias=30: [{"id": "1", "nombre": "P3", "asignatura": "BD", "ts": t + 3 * 86400, "url": ""}]
    pl = _plan()
    assert avisos.sincronizar(pl) == 2 and avisos.sincronizar(pl) == 0, "no debe duplicar avisos"
    assert "BEGIN:VALARM" in avisos.exportar_ics(avisos.eventos_ubu(), TMP).read_text(encoding="utf-8")


@prueba
def novedades_ubu():
    import novedades

    novedades.FOTO = TMP / "novedades.json"
    e = {"notas": [], "mods": [{"id": 1, "name": "Tema 1", "modname": "resource", "contents": [{"timemodified": 1}]}], "disc": []}

    class U:
        def yo(s): return {"userid": 1}
        def cursos(s): return [{"id": 7, "nombre": "Bases de datos", "fin": None}]
        def ws(s, fn, **p):
            return {"core_course_get_contents": [{"modules": e["mods"]}],
                    "gradereport_user_get_grade_items": {"usergrades": [{"gradeitems": e["notas"]}]},
                    "mod_forum_get_forums_by_courses": [{"id": 3, "type": "news"}],
                    "mod_forum_get_forum_discussions": {"discussions": e["disc"]}}[fn]

    assert novedades.revisar(U(), solo_foto=True) == {}
    e["notas"].append({"id": 2, "itemname": "Parcial", "graderaw": 7, "gradeformatted": "7,00", "itemtype": "mod"})
    e["disc"].append({"discussion": 9, "name": "Notas provisionales"})
    c = novedades.revisar(U())
    assert len(c["Bases de datos"]) == 2 and "7,00" not in novedades.frase(c), "las notas no se dicen en voz alta"


@prueba
def calculo_de_notas():
    from ubu import calcular_nota

    r = calcular_nota([{"nombre": "Teoría", "peso": 70, "minimo": 5}, {"nombre": "Prácticas", "peso": 30, "nota": 8}], 5)
    assert r["nota_actual_acumulada"] == 2.4 and abs(r["media_necesaria_en_lo_pendiente"] - 3.71) < 0.01
    assert r["minimos_pendientes"] == ["Teoría ≥ 5"]


@prueba
def cerrar_programas():
    cb, dichos = _cerebro()
    estado = {"procs": ["Blitz", "explorer"]}
    sw = types.ModuleType("sistema_win")
    sw.nombres_procesos = lambda: list(estado["procs"])
    sw.ventanas = lambda: [(1, "Blitz", "Blitz")]
    sw.cerrar_ventanas_de = lambda f: (estado.update(procs=["explorer"]), 1)[1]
    sw.terminar_procesos = lambda n: {"cerrados": 1}
    real = sys.modules.get("sistema_win")
    sys.modules["sistema_win"] = sw
    import cerebro

    dormir, cerebro.time.sleep = cerebro.time.sleep, lambda x: None
    try:
        assert cb._cerrar_programa("blitz") == {"cerrado": "blitz"}
        estado["procs"] = ["explorer"]
        assert "error" in cb._cerrar_programa("chrome")
    finally:
        cerebro.time.sleep = dormir
        if real:
            sys.modules["sistema_win"] = real
        else:
            sys.modules.pop("sistema_win")


@prueba
def clave_de_reserva_si_se_agota_el_cupo():
    import requests

    import gemini

    g = gemini.Gemini("CLAVE_PRINCIPAL", {})
    g.reservas = ["CLAVE_RESERVA"]
    usadas = []

    class R:
        def __init__(self, code): self.status_code, self.text = code, "x"
        def json(self): return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

    def post(url, headers=None, json=None, timeout=0):
        usadas.append(headers["x-goog-api-key"])
        return R(429 if headers["x-goog-api-key"] == "CLAVE_PRINCIPAL" else 200)

    real, requests.post = requests.post, post
    try:
        assert g.generar("m", {"contents": []})["candidates"]
    finally:
        requests.post = real
    assert usadas == ["CLAVE_PRINCIPAL", "CLAVE_RESERVA"] and g.clave == "CLAVE_RESERVA"


@prueba
def voz_por_frases():
    import jarvis

    v = jarvis.Voz.__new__(jarvis.Voz)
    hechos = []
    v._sintetizar = lambda t: (hechos.append(t), str(TMP / f"{len(hechos)}.mp3"))[1]

    class MX:
        class music:
            load = staticmethod(lambda f: None)
            set_volume = staticmethod(lambda x: None)
            play = staticmethod(lambda: None)
            get_busy = staticmethod(lambda: False)
            unload = staticmethod(lambda: None)

    v._mixer_ok, v._volumen = (lambda: MX), (lambda: 1)
    v._decir_por_frases("Primera frase corta. Segunda frase. Tercera frase con más palabras para que sea larga.")
    assert hechos[0] == "Primera frase corta." and len(hechos) == 2, hechos


@prueba
def cambia_de_modelo_si_se_agota():
    import requests

    import gemini

    g = gemini.Gemini("K", {})
    g._modelos = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash"]
    usados = []

    class R:
        def __init__(self, c): self.status_code, self.text = c, "x"
        def json(self): return {"ok": 1}

    def post(url, headers=None, json=None, timeout=0):
        m = url.split("/models/")[1].split(":")[0]
        usados.append(m)
        return R(429 if "3.5" in m else 200)

    real, requests.post = requests.post, post
    try:
        assert g.generar("gemini-3.5-flash-lite", {}) == {"ok": 1}
        usados.clear()
        g.generar("gemini-3.5-flash-lite", {})
        assert usados == ["gemini-3.1-flash-lite"], "el modelo agotado debe saltarse directamente"
    finally:
        requests.post = real


@prueba
def confirmaciones():
    import funciones

    ex = funciones.Extras.__new__(funciones.Extras)
    hecho = []
    ex.d, ex.t, ex.c = (lambda x: hecho.append(x)), "señor", types.SimpleNamespace(esperando_respuesta=False)
    ex.pedir_confirmacion("¿Lo hago?", lambda: hecho.append("HECHO"))
    assert ex.responder_confirmacion("no me has recordado que tenia a las dos de la tarde") is False, "una frase larga no es un 'no'"
    ex.pedir_confirmacion("¿Lo hago?", lambda: hecho.append("HECHO"))
    ex.confirmar_desde -= 100
    assert ex.responder_confirmacion("si") is False, "las preguntas caducan"
    ex.pedir_confirmacion("¿Lo hago?", lambda: hecho.append("HECHO"))
    assert ex.responder_confirmacion("si") and "HECHO" in hecho


@prueba
def ordenar_carpeta_y_deshacer():
    import sistema_win as sw

    import shutil

    d = Path.home() / "wiko_pruebas_borrame"  # dentro de la carpeta del usuario (fuera no deja tocar nada)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    for n in ["a.pdf", "b.jpg", "c.zip", "d.exe", "e.xyz"]:
        (d / n).write_text("x")
    (d / "Documentos").mkdir()
    (d / "Documentos" / "a.pdf").write_text("ya estaba")
    pl = sw.plan_ordenar(str(d))
    assert pl["total"] == 5 and pl["plan"]["Imágenes"] == ["b.jpg"]
    assert sw.ordenar(pl["carpeta"], pl["plan"])["movidos"] == 5
    assert (d / "Documentos" / "a (1).pdf").exists() and (d / "Documentos" / "a.pdf").read_text() == "ya estaba", "no se pisa nada"
    try:
        assert sw.deshacer_orden(str(d))["devueltos"] == 5 and (d / "a.pdf").exists()
    finally:
        shutil.rmtree(d, ignore_errors=True)


@prueba
def nombres_de_entregas():
    import avisos

    assert avisos.limpiar_nombre("Se cierra Exámen prácticas (40 %)") == "Exámen prácticas (40 %)"
    assert avisos.limpiar_nombre("Entrega P3 está en fecha de entrega") == "Entrega P3"


@prueba
def apuntes_sin_pdf_unico():
    import jarvis

    base = TMP / "UNI"
    temas = base / "GENETICA" / "apuntes_bea"
    temas.mkdir(parents=True)
    for i in range(2, 6):
        (temas / f"TEMA {i}.pdf").write_bytes(b"x" * 10)
    (temas / "Examen_241031.pdf").write_bytes(b"x" * 9999)
    c = jarvis.Comandos.__new__(jarvis.Comandos)
    c.uni = base
    c.archivos = lambda carpeta: [p for p in (base / carpeta).rglob("*") if p.is_file()]
    assert c.buscar_apuntes("GENETICA") == temas, "con temas sueltos se abre su carpeta, no un examen"


@prueba
def memoria_escrituras_concurrentes():
    from memoria import Recuerdos

    ruta = TMP / "recuerdos_concurrentes.json"
    m = Recuerdos(ruta)
    hilos = [threading.Thread(target=m.recordar, args=(f"recuerdo concurrente {i}",)) for i in range(20)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=3)
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    assert len(datos) == 20 and len({r["id"] for r in datos}) == 20


@prueba
def ollama_cache_no_expuesta():
    from ia_local import Ollama

    o = Ollama({})
    o._modelos, o._visto = ["qwen3:latest"], time.time()
    copia = o.modelos()
    copia.append("modelo_falso")
    assert o.modelos() == ["qwen3:latest"]


@prueba
def automatizaciones_no_duplica_ejecuciones():
    from automatizaciones import Planificador

    p = Planificador.__new__(Planificador)
    p.lock = threading.RLock()
    p.cond = threading.Condition(p.lock)
    p.en_marcha = set()
    p.a = types.SimpleNamespace(modos=types.SimpleNamespace(actual="normal"))
    puerta = threading.Event()
    a = {"id": 987654, "nombre": "Prueba", "prioridad": "normal", "condiciones": {}, "historial": []}

    def correr(item, motivo, datos):
        try:
            puerta.wait(2)
        finally:
            with p.lock:
                p.en_marcha.discard(item["id"])

    p._correr = correr
    try:
        primero = p._lanzar(a, "prueba")
        segundo = p._lanzar(a, "prueba")
        assert "lanzada" in primero and "omitida" in segundo
    finally:
        puerta.set()


@prueba
def spotify_artista_en_otro_campo():
    cb, dichos = _cerebro()
    vistos = []
    cb._poner_musica = lambda sp, tipo, q, a: vistos.append((tipo, q)) or {"ok": True}
    sp = types.SimpleNamespace(configurado=True, conectado=True)
    cb.c.extras._sp = lambda: sp
    cb._spotify({"accion": "reproducir", "tipo": "artista", "artista": "Lucho RK"})
    assert vistos == [("artista", "Lucho RK")]


@prueba
def lol_se_lanza_directo():
    import apps

    lanzado = []
    real_c, real_p, real_a = apps._riot_client, apps.subprocess.Popen, apps._proceso_activo
    apps._riot_client = lambda: Path("C:/Riot Games/Riot Client/RiotClientServices.exe")
    apps.subprocess.Popen = lambda args, **k: lanzado.append(args)
    apps._proceso_activo = lambda f: True
    try:
        assert apps.abrir_juego_riot("abre el lol") == "league_of_legends"
        assert "--launch-product=league_of_legends" in lanzado[0]
        assert apps.abrir_juego_riot("abre spotify") is None
        assert apps.abrir_juego_riot("pon el valorant") == "valorant"
    finally:
        apps._riot_client, apps.subprocess.Popen, apps._proceso_activo = real_c, real_p, real_a


if __name__ == "__main__":
    mal = [(n, e) for n, e in RESULTADOS if e]
    for n, e in RESULTADOS:
        print(("✗ " if e else "✓ ") + n)
    for n, e in mal:
        print(f"\n--- {n} ---\n{e}")
    print(f"\n{len(RESULTADOS) - len(mal)}/{len(RESULTADOS)} pruebas correctas")
    sys.exit(1 if mal else 0)
