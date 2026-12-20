# -*- coding: utf-8 -*-
"""Memoria a largo plazo de Wiko: recuerdos que se pueden consultar, editar y borrar (recuerdos.json),
y búsqueda en conversaciones pasadas (historial.jsonl)."""
import json
import threading
import time
import unicodedata
from datetime import datetime
from collections import deque
from functools import wraps
from pathlib import Path

DIR = Path(__file__).resolve().parent
ARCHIVO = DIR / "recuerdos.json"
HISTORIAL = DIR / "historial.jsonl"
CATEGORIAS = ["preferencia", "proyecto", "tarea", "decision", "persona", "dato"]
_lock = threading.Lock()


def _protegido(fn):
    @wraps(fn)
    def dentro(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return dentro


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


class Recuerdos:
    def __init__(self, archivo=ARCHIVO):
        self.archivo = Path(archivo)
        self._lock = threading.RLock()
        self.items = []
        try:
            self.items = json.loads(self.archivo.read_text(encoding="utf-8-sig"))
        except Exception:
            self.items = []

    @_protegido
    def _guardar(self):
        # Serializa escrituras entre instancias y evita dejar el JSON incompleto.
        with _lock:
            tmp = self.archivo.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.archivo)

    def _nuevo_id(self):
        return max([r["id"] for r in self.items] or [0]) + 1

    @_protegido
    def recordar(self, texto, categoria="dato"):
        texto = texto.strip()
        if not texto:
            raise ValueError("no hay nada que recordar")
        categoria = categoria if categoria in CATEGORIAS else "dato"
        n = _norm(texto)
        for r in self.items:  # no duplica: si ya está casi igual, lo actualiza
            if _norm(r["texto"]) == n:
                r["fecha"] = datetime.now().strftime("%Y-%m-%d")
                self._guardar()
                return r
        r = {"id": self._nuevo_id(), "texto": texto, "categoria": categoria,
             "fecha": datetime.now().strftime("%Y-%m-%d"), "hecho": False}
        self.items.append(r)
        self._guardar()
        return r

    @_protegido
    def buscar(self, consulta="", categoria=None, maximo=12):
        palabras = [w for w in _norm(consulta).split() if len(w) > 2]
        res = []
        for r in self.items:
            if categoria and r["categoria"] != categoria:
                continue
            t = _norm(r["texto"])
            puntos = sum(1 for w in palabras if w in t) if palabras else 1
            if puntos:
                res.append((puntos, r["id"], r))
        res.sort(key=lambda x: (-x[0], -x[1]))
        return [r for _, _, r in res[:maximo]]

    @_protegido
    def obtener(self, id_):
        for r in self.items:
            if r["id"] == int(id_):
                return r
        return None

    @_protegido
    def editar(self, id_, texto=None, categoria=None, hecho=None):
        r = self.obtener(id_)
        if not r:
            raise LookupError(f"no tengo el recuerdo {id_}")
        if texto:
            r["texto"] = texto.strip()
        if categoria in CATEGORIAS:
            r["categoria"] = categoria
        if hecho is not None:
            r["hecho"] = bool(hecho)
        r["fecha"] = datetime.now().strftime("%Y-%m-%d")
        self._guardar()
        return r

    @_protegido
    def borrar(self, id_):
        r = self.obtener(id_)
        if not r:
            raise LookupError(f"no tengo el recuerdo {id_}")
        self.items.remove(r)
        self._guardar()
        return r

    @_protegido
    def para_prompt(self, maximo=40):
        """Texto compacto para el sistema: preferencias y tareas pendientes primero."""
        orden = {"preferencia": 0, "tarea": 1, "proyecto": 2, "decision": 3, "persona": 4, "dato": 5}
        vivos = [r for r in self.items if not (r["categoria"] == "tarea" and r.get("hecho"))]
        vivos.sort(key=lambda r: (orden.get(r["categoria"], 9), -r["id"]))
        return "\n".join(f"  [{r['id']}] ({r['categoria']}) {r['texto']}" for r in vivos[:maximo])


def buscar_conversaciones(consulta, maximo=8, dias=90):
    """Busca en lo que el usuario le ha dicho a Wiko antes (solo frases dirigidas a Wiko)."""
    palabras = [w for w in _norm(consulta).split() if len(w) > 2]
    if not palabras or not HISTORIAL.exists():
        return []
    limite = time.time() - dias * 86400
    res = []
    # Lee solo las últimas 5.000 líneas sin cargar todo el historial en RAM.
    with HISTORIAL.open("r", encoding="utf-8", errors="ignore") as f:
        lineas = deque(f, maxlen=5000)
    for linea in lineas:
        try:
            e = json.loads(linea)
        except Exception:
            continue
        texto = e.get("texto") or e.get("orden") or e.get("t") or ""
        ts = e.get("ts") or e.get("hora") or 0
        if isinstance(ts, (int, float)) and ts and ts < limite:
            continue
        t = _norm(texto)
        puntos = sum(1 for w in palabras if w in t)
        if puntos:
            res.append((puntos, e.get("fecha") or (datetime.fromtimestamp(ts).strftime("%d/%m %H:%M") if isinstance(ts, (int, float)) and ts else ""), texto))
    res.sort(key=lambda x: -x[0])
    return [{"cuando": f, "dijo": t} for _, f, t in res[:maximo]]
