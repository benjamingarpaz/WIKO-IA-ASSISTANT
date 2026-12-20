# -*- coding: utf-8 -*-
"""Buscador universal de Wiko: encuentra archivos por nombre, contenido, fecha y tipo en tus carpetas autorizadas.

- Índice local SQLite FTS5 (indice.db): nombre, ruta, tipo, fecha, tamaño y el texto de documentos pequeños
  (PDF, Word, Excel, PowerPoint, texto y código). Límite de texto por archivo y de tamaño total.
- Incremental: solo vuelve a leer lo que ha cambiado (fecha/tamaño). Se pone al día al arrancar (con prioridad baja)
  y cuando Windows avisa de cambios en esas carpetas; nunca escanea el disco en bucle. Se pausa en modo gaming.
- Primero búsqueda convencional (rápida, sin IA); la IA solo ordena por significado si lo pides o no hay resultados."""
import os
import re
import sqlite3
import threading
import time
import unicodedata
import logging
import zipfile
from datetime import datetime
from pathlib import Path

logging.getLogger("pypdf").setLevel(logging.ERROR)  # PDFs raros: sin avisos en el registro
BASE = Path(__file__).resolve().parent
DB = BASE / "indice.db"
TEXTO_MAX = 20000          # caracteres de contenido guardados por archivo
LEER_MAX_MB = 25           # no se lee el contenido de archivos más grandes (solo el nombre)
EXCLUIR_DIRS = {"node_modules", ".git", "__pycache__", "venv", ".venv", "env", "build", "dist", "target", ".idea", ".gradle",
                "AppData", "$RECYCLE.BIN", "System Volume Information", "whisper", "modelo", "ubu_cache", ".cache", "site-packages"}
TIPOS = {
    "pdf": {".pdf"}, "word": {".docx", ".doc", ".odt", ".rtf"}, "excel": {".xlsx", ".xls", ".xlsm", ".csv", ".ods"},
    "presentacion": {".pptx", ".ppt", ".odp"}, "imagen": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm"}, "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg"},
    "codigo": {".py", ".java", ".js", ".ts", ".c", ".cpp", ".h", ".cs", ".sql", ".r", ".rmd", ".ipynb", ".html", ".css", ".json", ".xml", ".sh", ".bat", ".kt"},
    "texto": {".txt", ".md", ".log"}, "comprimido": {".zip", ".rar", ".7z"},
}
LEIBLES = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".txt", ".md", ".csv"} | TIPOS["codigo"]


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _tipo(ext):
    return next((k for k, v in TIPOS.items() if ext in v), "otro")


def extraer_texto(ruta):
    """Texto de un documento (solo lo necesario para buscar). Falla en silencio."""
    ext = ruta.suffix.lower()
    try:
        if ruta.stat().st_size > LEER_MAX_MB * 2**20:
            return ""
        if ext == ".pdf":
            from pypdf import PdfReader

            r = PdfReader(str(ruta))
            partes = []
            for pg in r.pages[:30]:
                partes.append(pg.extract_text() or "")
                if sum(map(len, partes)) > TEXTO_MAX:
                    break
            return " ".join(partes)[:TEXTO_MAX]
        if ext in (".docx", ".pptx", ".xlsx", ".xlsm"):
            with zipfile.ZipFile(ruta) as z:
                nombres = {".docx": ["word/document.xml"], ".xlsx": ["xl/sharedStrings.xml"], ".xlsm": ["xl/sharedStrings.xml"]}.get(
                    ext, sorted(n for n in z.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))[:40])
                xml = " ".join(z.read(n).decode("utf-8", "ignore") for n in nombres if n in z.namelist())
            return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))[:TEXTO_MAX]
        if ext in LEIBLES:
            with open(ruta, "r", encoding="utf-8", errors="ignore") as f:
                return f.read(TEXTO_MAX)
    except Exception:
        return ""
    return ""


class Buscador:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.pausa = threading.Event()   # modo gaming
        self.trabajando = False
        self.estado = "sin índice"
        self.ultimo = None
        self._con = None
        self._crear()

    def _db(self):
        if self._con is None:
            self._con = sqlite3.connect(str(DB), check_same_thread=False)
            self._con.execute("PRAGMA journal_mode=WAL")
            self._con.execute("PRAGMA cache_size=-4000")  # 4 MB de caché como mucho
        return self._con

    def _crear(self):
        with self.lock:
            c = self._db()
            c.execute("CREATE TABLE IF NOT EXISTS archivos(ruta TEXT PRIMARY KEY, nombre TEXT, ext TEXT, tipo TEXT, carpeta TEXT, "
                      "mtime REAL, tam INTEGER)")
            c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(ruta UNINDEXED, nombre, contenido, tokenize='unicode61 remove_diacritics 2')")
            c.commit()

    def carpetas(self):
        conf = self.cfg.get("buscador_carpetas")
        if conf:
            return [Path(x) for x in conf if Path(x).is_dir()]
        try:
            from sistema_win import carpetas_conocidas

            k = carpetas_conocidas()
            base = [k["escritorio"], k["documentos"], k["descargas"]]
        except Exception:
            base = [Path.home() / "Desktop", Path.home() / "Documents", Path.home() / "Downloads"]
        if self.cfg.get("carpeta_uni"):
            base.append(Path(self.cfg["carpeta_uni"]))
        res = []
        for p in base:  # sin repetir carpetas que ya están dentro de otra
            if p.is_dir() and not any(str(p).lower().startswith(str(q).lower() + os.sep) for q in base if q != p and q.is_dir()):
                res.append(p)
        return list(dict.fromkeys(res))

    # ---------------------------------------------------------------- indexación incremental
    def indexar(self, solo=None):
        """Recorre las carpetas autorizadas y actualiza solo lo nuevo o cambiado. Devuelve (nuevos, quitados)."""
        if self.trabajando:
            return (0, 0)
        self.trabajando = True
        self.estado = "indexando"
        try:
            from modulos import bajar_prioridad_hilo

            bajar_prioridad_hilo()
        except Exception:
            pass
        nuevos = quitados = 0
        try:
            c = self._db()
            conocidos = {r: (m, t) for r, m, t in c.execute("SELECT ruta, mtime, tam FROM archivos")}
            vistos = set()
            raices = [Path(solo)] if solo else self.carpetas()
            for raiz in raices:
                for dirpath, dirnames, filenames in os.walk(raiz):
                    dirnames[:] = [d for d in dirnames if d not in EXCLUIR_DIRS and not d.startswith(".")]
                    for fn in filenames:
                        while self.pausa.is_set():
                            time.sleep(2)  # modo gaming: espera sin hacer nada
                        if fn.startswith(("~$", ".")) or fn.endswith((".tmp", ".crdownload", ".part")):
                            continue
                        p = os.path.join(dirpath, fn)
                        try:
                            st = os.stat(p)
                        except OSError:
                            continue
                        vistos.add(p)
                        if conocidos.get(p) == (st.st_mtime, st.st_size):
                            continue
                        ruta = Path(p)
                        ext = ruta.suffix.lower()
                        texto = extraer_texto(ruta) if ext in LEIBLES else ""
                        with self.lock:
                            c.execute("INSERT OR REPLACE INTO archivos VALUES (?,?,?,?,?,?,?)",
                                      (p, fn, ext, _tipo(ext), dirpath, st.st_mtime, st.st_size))
                            c.execute("DELETE FROM fts WHERE ruta=?", (p,))
                            c.execute("INSERT INTO fts(ruta, nombre, contenido) VALUES (?,?,?)",
                                      (p, (ruta.stem + " " + Path(dirpath).name).replace("_", " ").replace("-", " "), texto))
                        nuevos += 1
                        if nuevos % 200 == 0:
                            with self.lock:
                                c.commit()
                            time.sleep(0.05)  # deja respirar al disco
            # lo que ya no existe se quita del índice
            if not solo:
                with self.lock:
                    for r in set(conocidos) - vistos:
                        c.execute("DELETE FROM archivos WHERE ruta=?", (r,))
                        c.execute("DELETE FROM fts WHERE ruta=?", (r,))
                        quitados += 1
            with self.lock:
                c.commit()
            self.ultimo = datetime.now().strftime("%d/%m %H:%M")
        finally:
            self.trabajando = False
            self.estado = "listo"
        return nuevos, quitados

    def info(self):
        c = self._db()
        n, = c.execute("SELECT COUNT(*) FROM archivos").fetchone()
        tam = DB.stat().st_size if DB.exists() else 0
        return {"archivos": n, "indice_mb": round(tam / 2**20, 1), "estado": self.estado, "ultima_actualizacion": self.ultimo,
                "carpetas": [str(p) for p in self.carpetas()]}

    def borrar_indice(self):
        with self.lock:
            c = self._db()
            c.execute("DELETE FROM archivos")
            c.execute("DELETE FROM fts")
            c.commit()
            c.execute("VACUUM")
        self.estado = "sin índice"

    # ---------------------------------------------------------------- búsqueda
    def buscar(self, consulta="", tipos=None, extensiones=None, desde_dias=None, hasta_dias=None, en_contenido=True,
               carpeta=None, maximo=20, orden="relevancia"):
        c = self._db()
        condiciones, params = [], []
        if tipos:
            condiciones.append("a.tipo IN (%s)" % ",".join("?" * len(tipos)))
            params += list(tipos)
        if extensiones:
            ex = ["." + e.lower().lstrip(".") for e in extensiones]
            condiciones.append("a.ext IN (%s)" % ",".join("?" * len(ex)))
            params += ex
        ahora = time.time()
        if desde_dias is not None:
            condiciones.append("a.mtime >= ?")
            params.append(ahora - float(desde_dias) * 86400)
        if hasta_dias is not None:
            condiciones.append("a.mtime <= ?")
            params.append(ahora - float(hasta_dias) * 86400)
        if carpeta:
            condiciones.append("lower(a.carpeta) LIKE ?")
            params.append(f"%{carpeta.lower()}%")
        palabras = [w for w in re.findall(r"\w+", _norm(consulta)) if len(w) > 1]
        filas = []
        if palabras:
            col = "" if en_contenido else "nombre:"
            fts = " AND ".join(f'{col}"{w}"*' for w in palabras)
            sql = ("SELECT a.ruta, a.nombre, a.tipo, a.mtime, a.tam, snippet(fts, 2, '«', '»', '…', 10), bm25(fts, 0, 5.0, 1.0) "
                   "FROM fts JOIN archivos a ON a.ruta = fts.ruta WHERE fts MATCH ?" + "".join(" AND " + x for x in condiciones) +
                   (" ORDER BY a.mtime DESC" if orden == "recientes" else " ORDER BY bm25(fts, 0, 5.0, 1.0)") + " LIMIT ?")
            try:
                filas = c.execute(sql, [fts] + params + [maximo]).fetchall()
            except sqlite3.OperationalError:
                filas = []
            if not filas and en_contenido:  # algunas palabras no coinciden: prueba con cualquiera de ellas
                fts2 = " OR ".join(f'"{w}"*' for w in palabras)
                try:
                    filas = c.execute(sql, [fts2] + params + [maximo]).fetchall()
                except sqlite3.OperationalError:
                    filas = []
        else:
            sql = ("SELECT a.ruta, a.nombre, a.tipo, a.mtime, a.tam, '', 0 FROM archivos a" +
                   (" WHERE " + " AND ".join(condiciones) if condiciones else "") + " ORDER BY a.mtime DESC LIMIT ?")
            filas = c.execute(sql, params + [maximo]).fetchall()
        return [{"ruta": r, "nombre": n, "tipo": t, "fecha": datetime.fromtimestamp(m).strftime("%d/%m/%Y %H:%M"),
                 "kb": round(s / 1024), "fragmento": (fr or "")[:200]} for r, n, t, m, s, fr, _ in filas]

    def proyectos(self, lenguaje=None):
        """Carpetas que parecen proyectos (Java: .java/pom.xml/.project; Python: .py; R; web...)."""
        c = self._db()
        marcas = {"java": (".java", ".kt"), "python": (".py", ".ipynb"), "r": (".r", ".rmd"), "web": (".html", ".js", ".ts"),
                  "sql": (".sql",), "c": (".c", ".cpp")}
        exts = marcas.get((lenguaje or "").lower(), sum(marcas.values(), ()))
        q = c.execute("SELECT carpeta, COUNT(*), MAX(mtime) FROM archivos WHERE ext IN (%s) GROUP BY carpeta ORDER BY MAX(mtime) DESC LIMIT 40"
                      % ",".join("?" * len(exts)), exts).fetchall()
        res, vistos = [], []
        for carpeta, n, m in q:
            # agrupa src/main/java/... en la raíz del proyecto
            raiz = re.split(r"[\\/](src|bin|out|lib)([\\/]|$)", carpeta)[0]
            if raiz in vistos:
                continue
            vistos.append(raiz)
            res.append({"proyecto": Path(raiz).name, "ruta": raiz, "archivos": n, "ultimo_cambio": datetime.fromtimestamp(m).strftime("%d/%m/%Y")})
        return res[:20]
