# -*- coding: utf-8 -*-
"""Memoria avanzada local de Wiko: SQLite y búsqueda híbrida ligera."""
import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB_PREDETERMINADA = BASE / "memoria_inteligente.sqlite3"
TIPOS = {"personal", "episodica", "semantica", "proyecto", "procedimental"}
SENSIBLE = re.compile(r"(?i)(api[_ -]?key|password|contrase(?:ña|na)|token\s*[:=]|bearer\s+[a-z0-9._-]{12,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|\b\d{8}[A-Z]\b)")
STOP = {"para", "como", "desde", "hasta", "esto", "esta", "este", "tengo", "quiero", "sobre", "cuando", "donde", "porque", "hacer", "estar", "tener", "con", "por", "una", "uno", "que", "del", "las", "los", "and", "the"}


def _normalizar(texto):
    texto = unicodedata.normalize("NFD", str(texto or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", texto)).strip()


def _palabras(texto):
    return {p for p in _normalizar(texto).split() if len(p) > 2 and p not in STOP}


def _ahora():
    return datetime.now().isoformat(timespec="seconds")


class MemoriaInteligente:
    """Almacén independiente y compatible con recuerdos.json."""

    def __init__(self, archivo=DB_PREDETERMINADA, config=None):
        self.archivo = Path(archivo)
        self.config = config or {}
        self._lock = threading.RLock()
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        self._inicializar()

    def _conexion(self):
        con = sqlite3.connect(str(self.archivo), timeout=8)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=8000")
        return con

    def _inicializar(self):
        with self._lock, self._conexion() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("""CREATE TABLE IF NOT EXISTS recuerdos (
                id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT NOT NULL,
                normalizado TEXT NOT NULL, tipo TEXT NOT NULL, proyecto TEXT,
                etiquetas TEXT NOT NULL DEFAULT '[]', importancia INTEGER NOT NULL DEFAULT 3,
                confianza REAL NOT NULL DEFAULT 0.8, origen TEXT NOT NULL DEFAULT 'usuario',
                creado TEXT NOT NULL, actualizado TEXT NOT NULL, ultimo_acceso TEXT,
                accesos INTEGER NOT NULL DEFAULT 0, frecuencia INTEGER NOT NULL DEFAULT 1,
                caduca TEXT, estado TEXT NOT NULL DEFAULT 'activo', huella TEXT NOT NULL UNIQUE
            )""")
            con.execute("CREATE INDEX IF NOT EXISTS idx_recuerdos_tipo ON recuerdos(tipo, estado)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_recuerdos_proyecto ON recuerdos(proyecto, estado)")
            try:
                con.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS recuerdos_fts
                    USING fts5(texto, etiquetas, proyecto, content='recuerdos', content_rowid='id')""")
                con.executescript("""
                    CREATE TRIGGER IF NOT EXISTS recuerdos_ai AFTER INSERT ON recuerdos BEGIN
                      INSERT INTO recuerdos_fts(rowid,texto,etiquetas,proyecto)
                      VALUES(new.id,new.texto,new.etiquetas,coalesce(new.proyecto,''));
                    END;
                    CREATE TRIGGER IF NOT EXISTS recuerdos_ad AFTER DELETE ON recuerdos BEGIN
                      INSERT INTO recuerdos_fts(recuerdos_fts,rowid,texto,etiquetas,proyecto)
                      VALUES('delete',old.id,old.texto,old.etiquetas,coalesce(old.proyecto,''));
                    END;
                    CREATE TRIGGER IF NOT EXISTS recuerdos_au AFTER UPDATE ON recuerdos BEGIN
                      INSERT INTO recuerdos_fts(recuerdos_fts,rowid,texto,etiquetas,proyecto)
                      VALUES('delete',old.id,old.texto,old.etiquetas,coalesce(old.proyecto,''));
                      INSERT INTO recuerdos_fts(rowid,texto,etiquetas,proyecto)
                      VALUES(new.id,new.texto,new.etiquetas,coalesce(new.proyecto,''));
                    END;
                """)
                con.execute("INSERT INTO recuerdos_fts(recuerdos_fts) VALUES('rebuild')")
            except sqlite3.OperationalError:
                pass

    def guardar(self, texto, tipo="semantica", proyecto=None, etiquetas=None,
                importancia=3, confianza=0.8, origen="usuario", caduca_dias=None):
        texto = re.sub(r"\s+", " ", str(texto or "")).strip()
        if not texto:
            raise ValueError("El recuerdo está vacío.")
        texto = texto[:3000]
        if SENSIBLE.search(texto):
            raise ValueError("Parece contener una credencial o dato sensible; no se ha guardado.")
        tipo = tipo if tipo in TIPOS else "semantica"
        importancia = max(1, min(5, int(importancia)))
        confianza = max(0.0, min(1.0, float(confianza)))
        etiquetas = sorted({str(x).strip()[:40] for x in (etiquetas or []) if str(x).strip()})[:20]
        normalizado = _normalizar(texto)
        huella = hashlib.sha256((tipo + "|" + (proyecto or "") + "|" + normalizado).encode("utf-8")).hexdigest()
        ahora = _ahora()
        caduca = (datetime.now() + timedelta(days=max(1, int(caduca_dias)))).isoformat(timespec="seconds") if caduca_dias else None
        with self._lock, self._conexion() as con:
            existente = con.execute("SELECT id FROM recuerdos WHERE huella=?", (huella,)).fetchone()
            if existente:
                id_recuerdo = existente["id"]
                con.execute("""UPDATE recuerdos SET actualizado=?, frecuencia=frecuencia+1,
                    importancia=max(importancia,?), confianza=max(confianza,?), estado='activo',
                    caduca=coalesce(?,caduca) WHERE id=?""",
                    (ahora, importancia, confianza, caduca, id_recuerdo))
            else:
                cur = con.execute("""INSERT INTO recuerdos
                    (texto,normalizado,tipo,proyecto,etiquetas,importancia,confianza,origen,
                     creado,actualizado,caduca,huella)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (texto, normalizado, tipo, proyecto, json.dumps(etiquetas, ensure_ascii=False),
                     importancia, confianza, str(origen)[:40], ahora, ahora, caduca, huella))
                id_recuerdo = cur.lastrowid
        # La consulta se hace después del commit para que también sea visible en otra conexión SQLite.
        return self.obtener(id_recuerdo)

    def obtener(self, id_recuerdo):
        with self._lock, self._conexion() as con:
            r = con.execute("SELECT * FROM recuerdos WHERE id=?", (int(id_recuerdo),)).fetchone()
            return self._serializar(r) if r else None

    @staticmethod
    def _serializar(r):
        d = dict(r)
        try:
            d["etiquetas"] = json.loads(d.get("etiquetas") or "[]")
        except (ValueError, TypeError):
            d["etiquetas"] = []
        return d

    def buscar(self, consulta, tipo=None, proyecto=None, limite=8):
        palabras = _palabras(consulta)
        if not palabras:
            return []
        limite = max(1, min(30, int(limite)))
        where, params = ["estado='activo'"], []
        if tipo in TIPOS:
            where.append("tipo=?"); params.append(tipo)
        if proyecto:
            where.append("proyecto=?"); params.append(proyecto)
        with self._lock, self._conexion() as con:
            filas = con.execute("SELECT * FROM recuerdos WHERE " + " AND ".join(where), params).fetchall()
            fts_ids = set()
            try:
                consulta_fts = " OR ".join('"' + p.replace('"', '""') + '"' for p in sorted(palabras))
                fts_ids = {x[0] for x in con.execute("SELECT rowid FROM recuerdos_fts WHERE recuerdos_fts MATCH ? LIMIT 100", (consulta_fts,))}
            except sqlite3.OperationalError:
                pass
            ahora, puntuados = datetime.now(), []
            for fila in filas:
                r = self._serializar(fila)
                texto = _normalizar(" ".join([r["texto"], r.get("proyecto") or "", " ".join(r["etiquetas"])]))
                presentes = sum(1 for p in palabras if p in texto)
                if not presentes:
                    continue
                score = (presentes / max(1, len(palabras))) * 5 + min(r["importancia"], 5) * 0.22
                if r["id"] in fts_ids:
                    score += 0.8
                if r.get("proyecto") and r["proyecto"] in _normalizar(consulta):
                    score += 1.0
                try:
                    edad = max(0.0, (ahora - datetime.fromisoformat(r["actualizado"])).total_seconds() / 86400)
                    score += 0.5 / (1 + edad / 30)
                except (ValueError, TypeError):
                    pass
                if r.get("caduca"):
                    try:
                        if datetime.fromisoformat(r["caduca"]) < ahora:
                            continue
                    except ValueError:
                        pass
                puntuados.append((score, r))
            puntuados.sort(key=lambda x: (x[0], x[1]["importancia"], x[1]["actualizado"]), reverse=True)
            salida = [r for _, r in puntuados[:limite]]
            if salida:
                con.executemany("UPDATE recuerdos SET ultimo_acceso=?, accesos=accesos+1 WHERE id=?",
                                [(_ahora(), r["id"]) for r in salida])
            return salida

    def contexto(self, consulta, limite=6, max_caracteres=1800):
        recuerdos = self.buscar(consulta, limite=limite)
        lineas, usados = [], 0
        for r in recuerdos:
            linea = f"- [{r['tipo']}] {r['texto']}"
            if r.get("proyecto"):
                linea += f" (proyecto: {r['proyecto']})"
            if usados + len(linea) > max_caracteres:
                break
            lineas.append(linea); usados += len(linea)
        return "\n".join(lineas)

    def observar_interaccion(self, usuario, asistente=""):
        if not self.config.get("memoria_inteligente_auto", True):
            return None
        u = re.sub(r"\s+", " ", str(usuario or "")).strip()
        a = re.sub(r"\s+", " ", str(asistente or "")).strip()
        if len(u) < 18 or SENSIBLE.search(u) or SENSIBLE.search(a):
            return None
        texto = "Usuario: " + u[:700]
        if a:
            texto += " | Respuesta: " + a[:500]
        return self.guardar(texto, tipo="episodica", importancia=2, confianza=0.65, origen="conversacion")

    def editar(self, id_recuerdo, texto=None, importancia=None, estado=None):
        actual = self.obtener(id_recuerdo)
        if not actual:
            raise LookupError("No existe ese recuerdo.")
        nuevo = str(texto).strip() if texto is not None else actual["texto"]
        if not nuevo or SENSIBLE.search(nuevo):
            raise ValueError("El texto nuevo está vacío o parece contener información sensible.")
        nuevo_estado = estado if estado in ("activo", "archivado") else actual["estado"]
        imp = max(1, min(5, int(importancia))) if importancia is not None else actual["importancia"]
        huella = hashlib.sha256((actual["tipo"] + "|" + (actual.get("proyecto") or "") + "|" + _normalizar(nuevo)).encode("utf-8")).hexdigest()
        with self._lock, self._conexion() as con:
            con.execute("UPDATE recuerdos SET texto=?,normalizado=?,huella=?,importancia=?,estado=?,actualizado=? WHERE id=?",
                        (nuevo, _normalizar(nuevo), huella, imp, nuevo_estado, _ahora(), int(id_recuerdo)))
        return self.obtener(id_recuerdo)

    def borrar(self, id_recuerdo):
        with self._lock, self._conexion() as con:
            return con.execute("DELETE FROM recuerdos WHERE id=?", (int(id_recuerdo),)).rowcount > 0

    def consolidar(self):
        ahora = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conexion() as con:
            caducados = con.execute("UPDATE recuerdos SET estado='archivado', actualizado=? WHERE estado='activo' AND caduca IS NOT NULL AND caduca < ?",
                                    (ahora, ahora)).rowcount
            duplicados = con.execute("SELECT huella, MIN(id) AS conservar, COUNT(*) AS n FROM recuerdos GROUP BY huella HAVING COUNT(*) > 1").fetchall()
            fusionados = 0
            for d in duplicados:
                ids = [x[0] for x in con.execute("SELECT id FROM recuerdos WHERE huella=? ORDER BY id", (d["huella"],))]
                con.execute("UPDATE recuerdos SET frecuencia=frecuencia+? WHERE id=?", (len(ids)-1, ids[0]))
                con.executemany("DELETE FROM recuerdos WHERE id=?", [(i,) for i in ids[1:]])
                fusionados += len(ids)-1
            return {"archivados": caducados, "duplicados_fusionados": fusionados}

    def estadisticas(self):
        with self._lock, self._conexion() as con:
            total = con.execute("SELECT count(*) FROM recuerdos").fetchone()[0]
            activos = con.execute("SELECT count(*) FROM recuerdos WHERE estado='activo'").fetchone()[0]
            tipos = {r[0]: r[1] for r in con.execute("SELECT tipo,count(*) FROM recuerdos WHERE estado='activo' GROUP BY tipo")}
            return {"total": total, "activos": activos, "por_tipo": tipos, "archivo": str(self.archivo)}
