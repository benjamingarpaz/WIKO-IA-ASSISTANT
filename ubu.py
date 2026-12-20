# -*- coding: utf-8 -*-
"""UBUVirtual para el cerebro de Wiko: asignaturas, notas con su estructura, guías docentes y cálculo de la nota final.

- Usa el mismo acceso que el conector de UBUVirtual (~/.ubuvirtual-mcp/token.json); no pide contraseñas.
- Las guías docentes son públicas: https://ubuvirtual.ubu.es/mod/guiadocente/get_guiadocente.php?asignatura=CODIGO&cursoacademico=AÑO
  Se descargan una vez (ubu_cache/) y Gemini extrae los criterios de evaluación, que también se guardan.
- Las cuentas de la nota final las hace calcular_nota() de forma exacta (no la IA de cabeza)."""
import base64
import html
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import requests

WS = "https://ubuvirtual.ubu.es/webservice/rest/server.php"
GUIA = "https://ubuvirtual.ubu.es/mod/guiadocente/get_guiadocente.php?asignatura={codigo}&cursoacademico={anio}"
CACHE = Path(__file__).resolve().parent / "ubu_cache"
TOKEN = Path.home() / ".ubuvirtual-mcp" / "token.json"


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _limpio(h):
    """HTML de Moodle -> texto."""
    t = re.sub(r"<[^>]+>", " ", str(h or ""))
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def _num(t):
    """'9,50' -> 9.5 ; '-' -> None"""
    m = re.search(r"-?\d+(?:[.,]\d+)?", _limpio(t))
    return float(m.group().replace(",", ".")) if m else None


def curso_academico(hoy=None):
    hoy = hoy or datetime.now()
    return hoy.year if hoy.month >= 8 else hoy.year - 1


class UBU:
    def __init__(self, cfg):
        self.cfg = cfg
        self._info = None
        self._cursos = (0, None)
        CACHE.mkdir(exist_ok=True)

    # ---------------------------------------------------------------- acceso
    def token(self):
        if not TOKEN.exists():
            raise PermissionError("no tengo acceso a UBUVirtual: inicia sesión una vez con el conector de UBUVirtual")
        return json.loads(TOKEN.read_text(encoding="utf-8"))["token"]

    def ws(self, fn, **p):
        r = requests.post(WS, data={"wstoken": self.token(), "wsfunction": fn, "moodlewsrestformat": "json", **p}, timeout=20)
        d = r.json()
        if isinstance(d, dict) and d.get("exception"):
            if "token" in d.get("errorcode", "") or "invalidtoken" in d.get("errorcode", ""):
                raise PermissionError("el acceso a UBUVirtual ha caducado: vuelve a iniciar sesión con el conector")
            raise RuntimeError(d.get("message", "error de UBUVirtual"))
        return d

    def yo(self):
        if not self._info:
            i = self.ws("core_webservice_get_site_info")
            self._info = {"userid": i["userid"], "nombre": i.get("fullname", ""), "usuario": i.get("username", "")}
        return self._info

    # ---------------------------------------------------------------- asignaturas
    def cursos(self):
        if self._cursos[1] is not None and time.time() - self._cursos[0] < 3600:
            return self._cursos[1]
        res = []
        for c in self.ws("core_enrol_get_users_courses", userid=self.yo()["userid"]):
            m = re.search(r"\((\d{4})\s*#", c.get("shortname", "")) or re.search(r"\b(\d{4})\b", c.get("shortname", ""))
            res.append({"id": c["id"], "nombre": re.sub(r"\s*\(.*?\)\s*", " ", c["fullname"]).replace(" presencial", "").strip().lower().capitalize(),
                        "codigo": m.group(1) if m else None,
                        "fin": c.get("enddate"), "progreso": c.get("progress")})
        self._cursos = (time.time(), res)
        return res

    def buscar_curso(self, texto):
        """Encuentra la asignatura aunque se diga a medias ('bases', 'bioestadística', 'fisio', 'eda')."""
        n = _norm(texto)
        alias = {}
        for _carpeta, als in self.cfg.get("asignaturas", {}).items():
            for a in als:
                alias[_norm(a)] = _norm(als[0])
        siglas = {"eda": "estructuras de datos", "bbdd": "bases de datos", "bd": "bases de datos", "igps": "ingenieria y gestion",
                  "redes": "comunicaciones y redes", "fisiopato": "fisiopatologia"}
        objetivo = siglas.get(n) or alias.get(n) or n
        mejor, pm = None, 0
        for c in self.cursos():
            nc = _norm(c["nombre"])
            if c["codigo"] and c["codigo"] in n:
                return c
            palabras = [w for w in objetivo.split() if len(w) > 2]
            p = sum(1 for w in palabras if w in nc) / max(1, len(palabras))
            if objetivo in nc:
                p += 1
            if p > pm:
                mejor, pm = c, p
        if not mejor or pm < 0.5:
            raise LookupError(f"no encuentro la asignatura «{texto}». Tengo: " + ", ".join(c["nombre"] for c in self.cursos()))
        return mejor

    # ---------------------------------------------------------------- notas
    def notas(self, texto):
        c = self.buscar_curso(texto)
        uid = self.yo()["userid"]
        filas = []
        try:  # la tabla trae los nombres de las categorías y su jerarquía
            t = self.ws("gradereport_user_get_grades_table", courseid=c["id"], userid=uid)
            for fila in t["tables"][0]["tabledata"]:
                nombre = fila.get("itemname", {})
                if not isinstance(nombre, dict) or not nombre.get("content"):
                    continue
                nivel = int(re.search(r"level(\d+)", nombre.get("class", "") or "level1").group(1)) if "level" in (nombre.get("class") or "") else 1
                filas.append({"nombre": _limpio(nombre["content"]), "nivel": nivel,
                              "es_categoria": "category" in (nombre.get("class") or "") or "aggregate" in (nombre.get("class") or ""),
                              "nota": _num(fila.get("grade", {}).get("content")), "peso": _limpio(fila.get("weight", {}).get("content")) or None,
                              "rango": _limpio(fila.get("range", {}).get("content")) or None,
                              "comentario": _limpio(fila.get("feedback", {}).get("content"))[:200] or None})
        except Exception:
            filas = []
        if not filas:
            g = self.ws("gradereport_user_get_grade_items", courseid=c["id"], userid=uid)
            for i in g["usergrades"][0]["gradeitems"]:
                filas.append({"nombre": i.get("itemname") or ("TOTAL" if i.get("itemtype") == "course" else "(categoría sin nombre)"),
                              "es_categoria": i.get("itemtype") in ("category", "course"), "nota": i.get("graderaw"),
                              "max": i.get("grademax"), "peso": _limpio(i.get("weightformatted")) or None,
                              "comentario": _limpio(i.get("feedback"))[:200] or None})
        puestas = [f for f in filas if f["nota"] is not None]
        return {"asignatura": c["nombre"], "codigo": c["codigo"], "alumno": self.yo()["nombre"],
                "elementos": filas, "con_nota": len(puestas),
                "aviso": "En Moodle los pesos pueden estar mal configurados o salir 0 %; los porcentajes oficiales están en la guía docente "
                         "y a veces en el nombre de la actividad, p. ej. «(5%)». Hay actividades de otros grupos (101/102): usa las del grupo del alumno."}

    def resumen_notas(self):
        """Nota global de cada asignatura."""
        uid = self.yo()["userid"]
        g = self.ws("gradereport_overview_get_course_grades", userid=uid)
        por_id = {c["id"]: c["nombre"] for c in self.cursos()}
        return {"asignaturas": [{"asignatura": por_id.get(x["courseid"], x["courseid"]), "nota": x.get("grade")}
                                for x in g.get("grades", []) if x["courseid"] in por_id]}

    # ---------------------------------------------------------------- materiales
    def materiales(self, texto):
        c = self.buscar_curso(texto)
        res = []
        for s in self.ws("core_course_get_contents", courseid=c["id"]):
            for m in s.get("modules", []):
                if m.get("modname") in ("resource", "folder", "url", "page", "quiz", "assign"):
                    res.append(f"[{s.get('name', '')}] {m.get('name', '')} ({m.get('modname')})")
        return {"asignatura": c["nombre"], "materiales": res[:120]}

    # ---------------------------------------------------------------- guía docente
    def pdf_guia(self, c):
        if not c.get("codigo"):
            raise LookupError(f"no sé el código de {c['nombre']}")
        anio = curso_academico()
        ruta = CACHE / f"guia_{c['codigo']}_{anio}.pdf"
        if not ruta.exists() or time.time() - ruta.stat().st_mtime > 30 * 86400:
            r = requests.get(GUIA.format(codigo=c["codigo"], anio=anio), timeout=30)
            if r.status_code != 200 or not r.content.startswith(b"%PDF"):
                raise RuntimeError(f"la UBU no ha devuelto la guía docente de {c['nombre']} ({r.status_code})")
            ruta.write_bytes(r.content)
        return ruta

    def guia(self, texto, gemini, modelo, pregunta=None):
        """Criterios de evaluación (extraídos una vez y guardados) y, si se pregunta algo, la respuesta leyendo la guía."""
        c = self.buscar_curso(texto)
        pdf = self.pdf_guia(c)
        jcache = pdf.with_suffix(".json")
        criterios = None
        if jcache.exists():
            try:
                criterios = json.loads(jcache.read_text(encoding="utf-8"))
            except Exception:
                criterios = None
        datos_pdf = {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(pdf.read_bytes()).decode()}}
        if criterios is None:
            esquema = {"type": "object", "properties": {
                "asignatura": {"type": "string"}, "profesores": {"type": "array", "items": {"type": "string"}},
                "componentes": {"type": "array", "items": {"type": "object", "properties": {
                    "nombre": {"type": "string"}, "peso": {"type": "number", "description": "porcentaje 0-100"},
                    "minimo": {"type": "number", "description": "nota mínima sobre 10 para que cuente/aprobar (0 si no hay)"},
                    "recuperable": {"type": "boolean"}, "detalle": {"type": "string"}}, "required": ["nombre", "peso"]}},
                "reglas": {"type": "string", "description": "qué pasa si no llegas a un mínimo, cómo se calcula la nota, condiciones"},
                "segunda_convocatoria": {"type": "string"}, "evaluacion_excepcional": {"type": "string"}},
                "required": ["componentes", "reglas"]}
            r = gemini.generar(modelo, {"contents": [{"role": "user", "parts": [datos_pdf, {"text":
                "Extrae de esta guía docente el SISTEMA DE EVALUACIÓN de forma literal y exacta (pesos, notas mínimas, reglas, "
                "segunda convocatoria, evaluación excepcional) y el profesorado. No inventes nada que no ponga."}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": esquema}}, timeout=120)
            texto_r = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought"))
            criterios = json.loads(texto_r)
            criterios["fuente"] = GUIA.format(codigo=c["codigo"], anio=curso_academico())
            jcache.write_text(json.dumps(criterios, ensure_ascii=False, indent=1), encoding="utf-8")
        res = {"asignatura": c["nombre"], "codigo": c["codigo"], "criterios_evaluacion": criterios, "pdf_local": str(pdf)}
        if pregunta:
            r = gemini.generar(modelo, {"contents": [{"role": "user", "parts": [datos_pdf, {"text":
                f"Responde en español, de forma breve y exacta, solo con lo que dice esta guía docente: {pregunta}"}]}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 800}}, timeout=90)
            res["respuesta_de_la_guia"] = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
        return res


# ---------------------------------------------------------------- cálculo exacto
def calcular_nota(componentes, objetivo=5.0, escala=10.0):
    """componentes: [{nombre, peso (0-100), nota (0-10 o null si falta), minimo (0-10, opcional)}]
    Devuelve la nota actual, el máximo posible, lo que se necesita de media en lo pendiente para llegar al
    objetivo y los mínimos no cumplidos. Todo con aritmética exacta."""
    if not componentes:
        raise ValueError("faltan los componentes")
    total_peso = sum(float(c.get("peso") or 0) for c in componentes)
    if total_peso <= 0:
        raise ValueError("los pesos suman 0")
    aviso_peso = None if abs(total_peso - 100) < 0.01 else f"los pesos suman {total_peso:g} %, no 100 %: se reparte sobre {total_peso:g}"
    hechos, pendientes, detalle, por_debajo = 0.0, 0.0, [], []
    for c in componentes:
        peso = float(c.get("peso") or 0) / total_peso
        nota = c.get("nota")
        minimo = float(c.get("minimo") or 0)
        if nota is None or nota == "":
            pendientes += peso
            detalle.append(f"{c['nombre']}: pendiente (vale {peso * 100:.1f} %)" + (f", mínimo {minimo:g}" if minimo else ""))
            continue
        nota = max(0.0, min(escala, float(nota)))
        aporta = nota * peso
        hechos += aporta
        detalle.append(f"{c['nombre']}: {nota:g} × {peso * 100:.1f} % = {aporta:.3f}")
        if minimo and nota < minimo:
            por_debajo.append(f"{c['nombre']} ({nota:g} < {minimo:g})")
    res = {"nota_actual_acumulada": round(hechos, 3), "peso_pendiente_pct": round(pendientes * 100, 1),
           "nota_si_todo_lo_pendiente_fuera_0": round(hechos, 2), "nota_maxima_posible": round(hechos + pendientes * escala, 2),
           "desglose": detalle}
    if pendientes > 0:
        necesaria = (float(objetivo) - hechos) / pendientes
        res["media_necesaria_en_lo_pendiente"] = round(max(0.0, necesaria), 2)
        res["objetivo"] = objetivo
        res["alcanzable"] = necesaria <= escala
        # los mínimos de lo pendiente también hay que sacarlos
        minimos_pend = [f"{c['nombre']} ≥ {float(c['minimo']):g}" for c in componentes
                        if (c.get("nota") is None or c.get("nota") == "") and float(c.get("minimo") or 0) > 0]
        if minimos_pend:
            res["minimos_pendientes"] = minimos_pend
    else:
        res["nota_final"] = round(hechos, 2)
        res["aprobado_por_media"] = hechos >= 5
    if por_debajo:
        res["minimos_no_cumplidos"] = por_debajo
        res["ojo"] = "No llega al mínimo en alguna parte: según la guía puede no aprobar aunque la media dé 5 o más."
    if aviso_peso:
        res["aviso"] = aviso_peso
    return res


# ---------------------------------------------------------------- notas publicadas en archivos
PISTAS_NOTAS = re.compile(r"(calificaci|\bnotas?\b|resultado|\bacta|provisional|definitiv|revisi[oó]n|puntuaci|aprobad|suspens|evaluaci[oó]n final)", re.I)
CONTEXTO_EVAL = re.compile(r"(peso|% *en la nota|nota final|calificaci[oó]n m[aá]xima|sobre \d+ puntos|puntos|convocatoria|examen|prueba)", re.I)
EXT_LEIBLES = {".pdf", ".png", ".jpg", ".jpeg", ".xlsx", ".xlsm", ".csv", ".txt", ".html", ".htm", ".docx", ".ods"}


def _texto_tabla(ruta):
    """Excel/CSV/Word/HTML -> texto plano (filas separadas por saltos de línea)."""
    ext = ruta.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        wb = load_workbook(ruta, read_only=True, data_only=True)
        lineas = []
        for ws in wb.worksheets:
            lineas.append(f"## Hoja {ws.title}")
            for fila in ws.iter_rows(values_only=True):
                if any(v not in (None, "") for v in fila):
                    lineas.append(" | ".join("" if v is None else str(v) for v in fila))
        return "\n".join(lineas)
    if ext == ".csv" or ext == ".txt":
        return ruta.read_text(encoding="utf-8", errors="ignore")
    if ext in (".html", ".htm"):
        t = ruta.read_text(encoding="utf-8", errors="ignore")
        t = re.sub(r"</(tr|p|div|li|h\d)>", "\n", t, flags=re.I)
        return _limpio_lineas(t)
    if ext in (".docx", ".ods"):
        import zipfile

        with zipfile.ZipFile(ruta) as z:
            xml = z.read("word/document.xml" if ext == ".docx" else "content.xml").decode("utf-8", "ignore")
        xml = re.sub(r"</(w:p|w:tr|table:table-row|text:p)>", "\n", xml)
        xml = re.sub(r"</(w:tc|table:table-cell)>", " | ", xml)
        return _limpio_lineas(xml)
    return ""


def _limpio_lineas(t):
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return "\n".join(re.sub(r"[ \t]+", " ", l).strip() for l in t.splitlines() if l.strip())


def _mis_variantes(yo):
    """Formas en que puede aparecer el alumno: 'Garcia Paz, Benjamin', 'GARCÍA PAZ BENJAMÍN', usuario bgp1008..."""
    nombre = yo.get("nombre", "")
    partes = [p for p in re.split(r"[ ,]+", _norm(nombre)) if len(p) > 2]
    return partes, (yo.get("usuario") or "").split("@")[0].lower()


def _parece_alumno(linea):
    """Fila de un alumno: tiene un usuario de la UBU (abc1234), un DNI/NIE, o 'APELLIDOS, NOMBRE' seguido de datos."""
    return bool(re.search(r"\b[a-z]{2,4}\d{3,4}\b", linea.lower()) or re.search(r"\b[xyz]?\d{7,8}[a-z]?\b", linea.lower())
                or re.search(r"[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]+(?: [\wÁÉÍÓÚÑáéíóúñ]+)*, [A-ZÁÉÍÓÚÑ]", linea) and re.search(r"\d", linea))


def _es_mia(linea, partes, usuario):
    n = _norm(linea)
    if usuario and usuario in n:
        return True
    return len(partes) >= 2 and sum(1 for p in partes if re.search(rf"\b{re.escape(p)}\b", n)) >= min(3, len(partes))


class _NotasArchivos:
    """Mezcla para UBU: busca, descarga y lee archivos de notas."""

    def _candidatos_curso(self, c):
        archivos, contexto = [], []
        for s in self.ws("core_course_get_contents", courseid=c["id"]):
            for m in s.get("modules", []):
                desc = _limpio(m.get("description", ""))
                if m.get("modname") in ("label", "page") or desc:
                    txt = (m.get("name", "") + ". " + desc).strip()
                    if CONTEXTO_EVAL.search(txt):
                        contexto.append(txt[:300])
                for f in m.get("contents", []) or []:
                    nombre = f.get("filename", "")
                    if f.get("type") != "file" or Path(nombre).suffix.lower() not in EXT_LEIBLES:
                        continue
                    if PISTAS_NOTAS.search(m.get("name", "")) or PISTAS_NOTAS.search(nombre) or PISTAS_NOTAS.search(desc):
                        archivos.append({"origen": f"{c['nombre']} › {m.get('name', '')}", "archivo": nombre, "url": f.get("fileurl"),
                                         "fecha": f.get("timemodified", 0), "nota_profe": desc[:200] or None})
        # avisos del tablón (adjuntos y mensajes con notas)
        try:
            for foro in self.ws("mod_forum_get_forums_by_courses", **{"courseids[0]": c["id"]}):
                if foro.get("type") != "news":
                    continue
                d = self.ws("mod_forum_get_forum_discussions", forumid=foro["id"], sortorder=1, page=0, perpage=15)
                for di in d.get("discussions", []):
                    texto = di.get("subject", "") + " " + _limpio(di.get("message", ""))
                    if not PISTAS_NOTAS.search(texto):
                        continue
                    contexto.append(f"Aviso «{di.get('subject', '')}»: {_limpio(di.get('message', ''))[:300]}")
                    for at in di.get("attachments", []) or []:
                        if Path(at.get("filename", "")).suffix.lower() in EXT_LEIBLES:
                            archivos.append({"origen": f"{c['nombre']} › aviso «{di.get('subject', '')}»", "archivo": at["filename"],
                                             "url": at.get("fileurl"), "fecha": di.get("timemodified", 0), "nota_profe": None})
        except Exception:
            pass
        return archivos, contexto

    def _descargar(self, url, nombre):
        destino = CACHE / "archivos" / re.sub(r'[\\/:*?"<>|]', "_", nombre)
        destino.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(url, params={"token": self.token()}, timeout=40)
        if r.status_code != 200 or r.content[:15].lower().startswith((b"<!doctype", b"<html", b"{\"error")):
            raise RuntimeError(f"no he podido descargar {nombre}")
        destino.write_bytes(r.content)
        return destino

    def _leer(self, ruta, gemini, modelo, nota_profe=None):
        """Busca al alumno en el archivo. Devuelve {encontrado, filas, escala, ...} solo con SUS datos."""
        yo = self.yo()
        partes, usuario = _mis_variantes(yo)
        ext = ruta.suffix.lower()
        pista = f" Indicación del profesor junto al archivo: «{nota_profe}»." if nota_profe else ""
        esquema = {"type": "object", "properties": {
            "encontrado": {"type": "boolean"}, "titulo_documento": {"type": "string"},
            "filas": {"type": "array", "items": {"type": "object", "properties": {
                "concepto": {"type": "string"}, "nota": {"type": "number"}, "sobre": {"type": "number", "description": "nota máxima de ese apartado"},
                "texto_original": {"type": "string"}, "observaciones": {"type": "string"}}, "required": ["concepto"]}},
            "por_que_no": {"type": "string"}}, "required": ["encontrado"]}
        instr = (f"Esto es una lista de notas publicada por un profesor. Busca SOLO al alumno «{yo.get('nombre')}» (puede aparecer como "
                 f"apellidos y nombre, en mayúsculas, sin tildes, o por su usuario «{usuario}»). Devuelve únicamente SUS notas: cada "
                 "apartado con la nota y sobre cuánto es (si pone «sobre 3 puntos» o la columna lo indica). No devuelvas datos de otros "
                 "alumnos. Si la lista es anónima (solo DNI) o no aparece, encontrado=false y explica por qué." + pista)
        if ext == ".pdf":  # si el PDF tiene texto, se filtra aquí y solo salen sus líneas
            try:
                from pypdf import PdfReader

                lineas = [l for pg in PdfReader(str(ruta)).pages for l in (pg.extract_text() or "").splitlines() if l.strip()]
            except Exception:
                lineas = []
            if len(lineas) > 3:
                mias = [l for l in lineas if _es_mia(l, partes, usuario)]
                if not mias:
                    return {"encontrado": False, "por_que_no": "no aparece su nombre ni su usuario en el PDF (puede ser una lista por DNI)"}
                titulos = [l for l in lineas[:12] if not _parece_alumno(l)][:6]
                ext = ".txt-filtrado"
                parte_txt = "CABECERA:\n" + "\n".join(titulos) + "\n\nSUS LÍNEAS:\n" + "\n".join(mias[:10])
        if ext in (".pdf", ".png", ".jpg", ".jpeg"):
            mime = {".pdf": "application/pdf", ".png": "image/png"}.get(ext, "image/jpeg")
            parte = {"inline_data": {"mime_type": mime, "data": base64.b64encode(ruta.read_bytes()).decode()}}
        elif ext == ".txt-filtrado":
            parte = {"text": parte_txt}
        else:
            texto = _texto_tabla(ruta)
            lineas = texto.splitlines()
            mias = [l for l in lineas if _es_mia(l, partes, usuario)]
            if not mias:
                return {"encontrado": False, "por_que_no": "no aparece su nombre ni su usuario en el archivo"}
            # títulos de las columnas (sin filas de otros alumnos) + solo sus filas: los datos ajenos no salen del PC
            cabecera = "\n".join([l for l in lineas[:8] if not _parece_alumno(l)][:4])
            parte = {"text": f"CABECERA:\n{cabecera}\n\nSUS FILAS:\n" + "\n".join(mias[:10])}
        r = gemini.generar(modelo, {"contents": [{"role": "user", "parts": [parte, {"text": instr}]}],
                                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": esquema}},
                           timeout=120)
        return json.loads("".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")))

    def notas_en_archivos(self, texto, gemini, modelo, carpeta_local=None):
        cursos = [self.buscar_curso(texto)] if texto else self.cursos()
        indice_ruta = CACHE / "notas_archivos.json"
        try:
            indice = json.loads(indice_ruta.read_text(encoding="utf-8"))
        except Exception:
            indice = {}
        encontrados, sin_mi_nombre, contexto, errores = [], [], [], []
        candidatos = []
        for c in cursos:
            try:
                a, ctx = self._candidatos_curso(c)
                candidatos += a
                contexto += [f"[{c['nombre']}] {x}" for x in ctx]
            except Exception as e:
                errores.append(f"{c['nombre']}: {e}")
        if carpeta_local and Path(carpeta_local).is_dir():  # también lo que ya tienes descargado en tu carpeta de la uni
            limite = time.time() - 300 * 86400
            for f in Path(carpeta_local).rglob("*"):
                if f.is_file() and f.suffix.lower() in EXT_LEIBLES and PISTAS_NOTAS.search(f.stem) and f.stat().st_mtime > limite:
                    if not texto or _norm(texto)[:5] in _norm(str(f)):
                        candidatos.append({"origen": f"tu carpeta › {f.parent.name}", "archivo": f.name, "ruta": str(f),
                                           "fecha": int(f.stat().st_mtime), "nota_profe": None})
        for cand in candidatos[:25]:
            clave = f"{cand.get('url') or cand.get('ruta')}|{cand['fecha']}"
            if clave in indice:
                res = indice[clave]
            else:
                try:
                    ruta = Path(cand["ruta"]) if cand.get("ruta") else self._descargar(cand["url"], cand["archivo"])
                    res = self._leer(ruta, gemini, modelo, cand.get("nota_profe"))
                    indice[clave] = res
                except Exception as e:
                    errores.append(f"{cand['archivo']}: {e}")
                    continue
            item = {"donde": cand["origen"], "archivo": cand["archivo"], "fecha": datetime.fromtimestamp(cand["fecha"]).strftime("%d/%m/%Y") if cand["fecha"] else "",
                    "indicacion_profesor": cand.get("nota_profe")}
            if res.get("encontrado"):
                encontrados.append({**item, "notas": res.get("filas", []), "documento": res.get("titulo_documento")})
            else:
                sin_mi_nombre.append({**item, "motivo": res.get("por_que_no")})
        indice_ruta.write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"alumno": self.yo()["nombre"], "notas_en_archivos": encontrados, "archivos_sin_su_nombre": sin_mi_nombre,
                "pesos_y_avisos_de_los_profesores": contexto[:20], "errores": errores or None,
                "consejo": "Pasa cada nota a escala 10 (p. ej. 2,4 sobre 3 = 8 sobre 10) antes de usar calcular_nota."}


for _n in ("_candidatos_curso", "_descargar", "_leer", "notas_en_archivos"):  # UBU también sabe leer notas en archivos
    setattr(UBU, _n, getattr(_NotasArchivos, _n))
