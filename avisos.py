"""Avisos automáticos de la universidad: entregas y eventos de UBUVirtual -> recordatorios de Wiko y Google Calendar (.ics)."""
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
HECHOS = BASE / "avisos_ubu.json"
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


def eventos_ubu(dias=30):
    """Entregas y eventos con fecha de UBUVirtual: [{id, nombre, asignatura, ts, url}]."""
    import requests

    tok = Path.home() / ".ubuvirtual-mcp" / "token.json"
    if not tok.exists():
        raise RuntimeError("no hay sesión de UBUVirtual")
    token = json.loads(tok.read_text(encoding="utf-8"))["token"]
    ahora = int(time.time())
    r = requests.post("https://ubuvirtual.ubu.es/webservice/rest/server.php", timeout=15, data={
        "wstoken": token, "wsfunction": "core_calendar_get_action_events_by_timesort", "moodlewsrestformat": "json",
        "timesortfrom": ahora, "timesortto": ahora + dias * 86400, "limitnum": 50}).json()
    if isinstance(r, dict) and r.get("exception"):
        raise RuntimeError("la sesión de UBUVirtual ha caducado")
    res = []
    for e in r.get("events", []):
        asig = re.sub(r"\s*\(.*?\)\s*", " ", (e.get("course") or {}).get("fullname", "")).replace(" presencial", "").strip().capitalize()
        res.append({"id": str(e.get("id")), "nombre": limpiar_nombre(e.get("name", "")), "asignatura": asig, "ts": int(e["timesort"]),
                    "url": e.get("url") or (e.get("action") or {}).get("url", "")})
    return res


def limpiar_nombre(n):
    """'Se cierra Examen prácticas (40 %)' -> 'Examen prácticas (40 %)'."""
    n = re.sub(r"^\s*(se cierra|cierra|vence|se abre|apertura de|fecha de entrega de|fecha limite de|fecha límite de)\s*:?\s*", "", n, flags=re.I)
    n = re.sub(r"\s*(está en fecha de entrega|vence|se cierra|is due|closes)\s*$", "", n, flags=re.I)
    return n.strip() or "una entrega"


def _cuando(ts):
    d = datetime.fromtimestamp(ts)
    return f"el {DIAS[d.weekday()]} {d.day} a las {d.hour}:{d.minute:02d}"


def sincronizar(plan, notificar=None):
    """Crea (sin duplicar) un aviso la víspera a las 20:00 y otro 3 h antes de cada entrega. Devuelve cuántos nuevos."""
    try:
        hechos = json.loads(HECHOS.read_text(encoding="utf-8"))
    except Exception:
        hechos = {}
    ahora = datetime.now()
    nuevos = 0
    with plan.lock:  # textos de la primera versión: "Mañana a las X se cierra: Se cierra ..."
        cambiado = False
        for d in plan.items:
            m = re.match(r"(Mañana a las [\d:]+|Dentro de [\w ]+, a las [\d:]+,) se cierra: (?:Se cierra )?(.*)", d["texto"])
            if m:
                d["texto"] = m.group(1)[0].lower() + m.group(1)[1:].rstrip(",") + " tiene " + m.group(2).replace(" presencial", "")
                cambiado = True
        if cambiado:
            plan._guardar()
    for e in eventos_ubu():
        clave = f"{e['id']}@{e['ts']}"  # si cambian la fecha, se avisa de la nueva
        if clave in hechos:
            continue
        fin = datetime.fromtimestamp(e["ts"])
        texto = f"{e['nombre']}" + (f", de {e['asignatura']}" if e["asignatura"] else "")
        texto = texto.replace(" presencial", "")
        vispera = (fin - timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)
        if vispera > ahora:
            plan.añadir(vispera, f"mañana a las {fin.hour}:{fin.minute:02d} tiene {texto}", "recordatorio")
            nuevos += 1
        for horas in (3, 1):  # 3 h antes; si ya no da tiempo, 1 h antes
            antes = fin - timedelta(hours=horas)
            if antes > ahora:
                plan.añadir(antes, f"dentro de {'3 horas' if horas == 3 else 'una hora'}, a las {fin.hour}:{fin.minute:02d}, tiene {texto}",
                            "recordatorio")
                nuevos += 1
                break
        hechos[clave] = texto
    HECHOS.write_text(json.dumps(hechos, ensure_ascii=False, indent=1), encoding="utf-8")
    if nuevos and notificar:
        notificar("Avisos de la universidad", f"He programado {nuevos} avisos de entregas.", "universidad")
    return nuevos


def exportar_ics(eventos, carpeta=None):
    """Fichero .ics con las entregas (aviso 1 día y 2 horas antes) para importarlo en Google Calendar."""
    carpeta = carpeta or (Path.home() / "Documents" / "Wiko")
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"entregas_UBU_{datetime.now():%Y%m%d}.ics"

    def fmt(ts):
        return datetime.utcfromtimestamp(ts).strftime("%Y%m%dT%H%M%SZ")

    def esc(t):
        return t.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")

    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Wiko//UBU//ES", "CALSCALE:GREGORIAN"]
    for e in eventos:
        lineas += ["BEGIN:VEVENT", f"UID:ubu-{e['id']}-{e['ts']}@wiko", f"DTSTAMP:{fmt(time.time())}",
                   f"DTSTART:{fmt(e['ts'] - 1800)}", f"DTEND:{fmt(e['ts'])}",
                   f"SUMMARY:{esc(e['nombre'] + (' (' + e['asignatura'] + ')' if e['asignatura'] else ''))}",
                   f"DESCRIPTION:{esc('Entrega de UBUVirtual. ' + (e.get('url') or ''))}",
                   "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Entrega mañana", "TRIGGER:-P1D", "END:VALARM",
                   "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Entrega en 2 horas", "TRIGGER:-PT2H", "END:VALARM",
                   "END:VEVENT"]
    lineas.append("END:VCALENDAR")
    ruta.write_text("\r\n".join(lineas) + "\r\n", encoding="utf-8")
    return ruta


def bucle(asistente, cada_horas=6):
    """En segundo plano: al poco de arrancar y cada 6 h revisa UBUVirtual y programa los avisos nuevos."""
    time.sleep(90)
    while not asistente.oido.salir.is_set():
        try:
            from funciones import CONFIG_VIVA

            if CONFIG_VIVA.get("avisos_ubu", True):
                n = sincronizar(asistente.comandos.extras.plan, getattr(getattr(asistente, "notificador", None), "notificar", None))
                if n:
                    _log(f"avisos UBU: {n} nuevos")
        except Exception as e:
            _log(f"avisos UBU: {e}")
        asistente.oido.salir.wait(cada_horas * 3600)
