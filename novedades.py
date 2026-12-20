"""Avisa cuando suben algo nuevo a UBUVirtual: notas, materiales (archivos, temas, tareas) y anuncios del foro de novedades.
La primera vez solo memoriza cómo está todo; a partir de ahí compara y avisa de lo nuevo."""
import json
import re
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
FOTO = BASE / "novedades_ubu.json"


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


def _limpio(t):
    return re.sub(r"\s+", " ", re.sub(r"<.*?>", " ", str(t or ""))).strip()


def foto_curso(ubu, c, uid):
    """Estado actual de una asignatura: materiales, notas y anuncios."""
    f = {"materiales": {}, "notas": {}, "anuncios": {}}
    for sec in ubu.ws("core_course_get_contents", courseid=c["id"]):
        for m in sec.get("modules", []):
            if not m.get("uservisible", True) or m.get("modname") == "label":
                continue
            ficheros = m.get("contents") or []
            huella = max([x.get("timemodified") or 0 for x in ficheros] + [0])
            f["materiales"][str(m["id"])] = {"nombre": _limpio(m.get("name")), "tipo": m.get("modname"), "huella": huella,
                                            "nf": len(ficheros)}
    try:
        g = ubu.ws("gradereport_user_get_grade_items", courseid=c["id"], userid=uid)
        for i in g["usergrades"][0]["gradeitems"]:
            if i.get("itemtype") == "course" or i.get("graderaw") is None:
                continue
            f["notas"][str(i["id"])] = {"nombre": _limpio(i.get("itemname")) or "(sin nombre)",
                                       "nota": i.get("gradeformatted") or i.get("graderaw")}
    except Exception as e:
        _log(f"novedades notas {c['nombre']}: {e}")
    try:
        foros = ubu.ws("mod_forum_get_forums_by_courses", **{"courseids[0]": c["id"]})
        for fo in foros:
            if fo.get("type") != "news":
                continue
            d = ubu.ws("mod_forum_get_forum_discussions", forumid=fo["id"], sortorder=-1, page=0, perpage=5)
            for x in d.get("discussions", []):
                f["anuncios"][str(x.get("discussion") or x.get("id"))] = _limpio(x.get("subject") or x.get("name"))
    except Exception as e:
        _log(f"novedades foro {c['nombre']}: {e}")
    return f


def comparar(antes, ahora):
    """Lista de novedades [{tipo, texto}] entre dos fotos de una asignatura."""
    res = []
    for k, n in ahora["notas"].items():
        if k not in antes.get("notas", {}):
            res.append({"tipo": "nota", "texto": f"nota nueva en «{n['nombre']}»", "detalle": f"{n['nombre']}: {n['nota']}"})
        elif str(antes["notas"][k]["nota"]) != str(n["nota"]):
            res.append({"tipo": "nota", "texto": f"han cambiado la nota de «{n['nombre']}»", "detalle": f"{n['nombre']}: {n['nota']}"})
    for k, t in ahora["anuncios"].items():
        if k not in antes.get("anuncios", {}):
            res.append({"tipo": "anuncio", "texto": f"anuncio «{t}»"})
    for k, m in ahora["materiales"].items():
        a = antes.get("materiales", {}).get(k)
        if a is None:
            res.append({"tipo": "material", "texto": f"nuevo: «{m['nombre']}»"})
        elif m["huella"] > a.get("huella", 0) or m["nf"] > a.get("nf", 0):
            res.append({"tipo": "material", "texto": f"actualizado: «{m['nombre']}»"})
    return res


def revisar(ubu, solo_foto=False):
    """Revisa todas las asignaturas del curso. Devuelve {asignatura: [novedades]} (vacío la primera vez)."""
    try:
        viejo = json.loads(FOTO.read_text(encoding="utf-8"))
    except Exception:
        viejo = {}
    uid = ubu.yo()["userid"]
    nuevo, cambios = {}, {}
    ahora = time.time()
    for c in ubu.cursos():
        if c.get("fin") and c["fin"] < ahora - 45 * 86400:
            continue  # asignaturas ya terminadas
        try:
            f = foto_curso(ubu, c, uid)
        except PermissionError:
            raise
        except Exception as e:
            _log(f"novedades {c['nombre']}: {e}")
            if str(c["id"]) in viejo:
                nuevo[str(c["id"])] = viejo[str(c["id"])]
            continue
        nuevo[str(c["id"])] = f
        if str(c["id"]) in viejo and not solo_foto:
            n = comparar(viejo[str(c["id"])], f)
            if n:
                cambios[c["nombre"]] = n
    FOTO.write_text(json.dumps(nuevo, ensure_ascii=False), encoding="utf-8")
    return cambios


def frase(cambios):
    """Texto corto para decir en voz (sin decir las notas en alto)."""
    partes = []
    for asig, ns in cambios.items():
        tipos = {}
        for n in ns:
            tipos[n["tipo"]] = tipos.get(n["tipo"], 0) + 1
        trozos = []
        if tipos.get("nota"):
            trozos.append("una nota nueva" if tipos["nota"] == 1 else f"{tipos['nota']} notas nuevas")
        if tipos.get("anuncio"):
            trozos.append("un anuncio" if tipos["anuncio"] == 1 else f"{tipos['anuncio']} anuncios")
        if tipos.get("material"):
            trozos.append("material nuevo" if tipos["material"] == 1 else f"{tipos['material']} materiales nuevos o cambiados")
        partes.append(f"en {asig}, " + (", ".join(trozos[:-1]) + " y " + trozos[-1] if len(trozos) > 1 else trozos[0]))
    return "Novedades en UBUVirtual: " + "; ".join(partes) + "."


def detalle(cambios):
    return "\n".join(f"📚 {asig}:\n" + "\n".join("  • " + (n.get("detalle") or n["texto"]) for n in ns) for asig, ns in cambios.items())


def bucle(asistente):
    """Cada 'novedades_minutos' (30 por defecto) mira UBUVirtual; avisa por voz (corto), notificación y en la ventana."""
    from funciones import CONFIG_VIVA
    from ubu import UBU

    time.sleep(150)
    ubu = UBU(getattr(asistente, "cfg", None) or asistente.comandos.cfg)
    primera = not FOTO.exists()
    while not asistente.oido.salir.is_set():
        if CONFIG_VIVA.get("novedades_ubu", True):
            try:
                cambios = revisar(ubu, solo_foto=primera)
                if primera:
                    _log("novedades UBU: estado inicial guardado; a partir de ahora aviso de lo nuevo")
                primera = False
                if cambios:
                    _log(f"novedades UBU: {json.dumps(cambios, ensure_ascii=False)[:400]}")
                    hay_nota = any(n["tipo"] == "nota" for ns in cambios.values() for n in ns)
                    ui = getattr(asistente, "ui", None)
                    if ui is not None:
                        ui.mensaje("sistema", detalle(cambios))
                    notif = getattr(asistente, "notificador", None)
                    if notif:
                        notif.notificar("UBUVirtual", frase(cambios).replace("Novedades en UBUVirtual: ", ""), "universidad",
                                        "alta" if hay_nota else "normal")
                    modo = getattr(getattr(asistente, "modos", None), "actual", "normal")
                    if modo != "gaming":
                        asistente.comandos.decir(frase(cambios) + (" Las notas las tiene en la ventana." if hay_nota else ""))
            except PermissionError:
                _log("novedades UBU: la sesión de UBUVirtual ha caducado")
            except Exception as e:
                _log(f"novedades UBU: {e}")
        asistente.oido.salir.wait(max(10, int(CONFIG_VIVA.get("novedades_minutos", 30))) * 60)
