# -*- coding: utf-8 -*-
"""Automatizaciones programadas de Wiko: UN solo planificador para todas.

- Las de hora/fecha/intervalo esperan en un único hilo que duerme hasta la próxima (Condition.wait): no hay un
  proceso ni un bucle por automatización.
- Las de eventos (inicio de Wiko/Windows, app abierta o cerrada, descarga terminada, archivo nuevo, tarea terminada,
  cambio de modo, batería) se disparan por el bus de eventos.
- Acción: una orden en lenguaje natural (como si la dijeras tú), una habilidad o una herramienta concreta.
- Sin ejecuciones duplicadas (si ya está corriendo, no se lanza otra), historial, errores notificados.
- En modo gaming solo corren las marcadas como esenciales (prioridad alta)."""
import heapq
import json
import threading
import time
from functools import wraps
from datetime import datetime, timedelta
from pathlib import Path

ARCHIVO = Path(__file__).resolve().parent / "automatizaciones.json"
DISPARADORES = ["hora", "fecha", "intervalo", "inicio", "app_abierta", "app_cerrada", "descarga_terminada", "archivo_nuevo",
                "tarea_terminada", "modo", "bateria"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


def _protegido(fn):
    """Serializa el acceso al estado compartido del planificador."""
    @wraps(fn)
    def dentro(self, *args, **kwargs):
        with self.lock:
            return fn(self, *args, **kwargs)
    return dentro


def proxima(disp, desde=None):
    """Próximo momento (timestamp) de una automatización de tiempo, o None."""
    desde = desde or datetime.now()
    t = disp.get("tipo")
    if t == "fecha":
        try:
            f = datetime.fromisoformat(str(disp["valor"]).replace("T", " "))
        except Exception:
            return None
        return f.timestamp() if f > desde else None
    if t == "intervalo":
        return (desde + timedelta(minutes=max(15, int(disp.get("cada_min") or 60)))).timestamp()
    if t == "hora":
        try:
            h, m = (int(x) for x in str(disp.get("valor", "09:00")).split(":")[:2])
        except Exception:
            return None
        dias = disp.get("dias") or list(range(7))
        dias = [DIAS.index(d) if isinstance(d, str) and d in DIAS else int(d) for d in dias]
        for i in range(0, 8):
            c = (desde + timedelta(days=i)).replace(hour=h, minute=m, second=0, microsecond=0)
            if c > desde and c.weekday() in dias:
                return c.timestamp()
    return None


class Planificador:
    def __init__(self, asistente):
        self.a = asistente
        self.items = []
        self.cola = []                    # (momento, id, versión)
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.en_marcha = set()
        self.parar = False
        self.hilo = None
        self._suscrito = False
        try:
            self.items = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        except Exception:
            self.items = []

    # ---------------------------------------------------------------- almacenamiento
    @_protegido
    def _guardar(self):
        # Escritura atómica: un cierre inesperado no deja el JSON a medias.
        tmp = ARCHIVO.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(ARCHIVO)

    @_protegido
    def obtener(self, id_o_nombre):
        for x in self.items:
            if str(x["id"]) == str(id_o_nombre) or x["nombre"].lower() == str(id_o_nombre).lower():
                return x
        for x in self.items:
            if str(id_o_nombre).lower() in x["nombre"].lower():
                return x
        return None

    @_protegido
    def crear(self, nombre, disparador, accion, descripcion="", condiciones=None, prioridad="normal"):
        if disparador.get("tipo") not in DISPARADORES:
            raise ValueError(f"disparador no válido: {disparador.get('tipo')}")
        if accion.get("tipo") not in ("orden", "habilidad", "herramienta") or not accion.get("valor"):
            raise ValueError("falta la acción")
        if accion["tipo"] == "herramienta" and accion["valor"] in ("parada_emergencia", "modulo", "crear_automatizacion"):
            raise PermissionError("esa herramienta no se puede automatizar")
        a = {"id": int(time.time() * 1000) % 10**9, "nombre": nombre[:60], "descripcion": descripcion, "disparador": disparador,
             "condiciones": condiciones or {}, "accion": accion, "prioridad": prioridad, "estado": "activa",
             "creada": datetime.now().strftime("%Y-%m-%d %H:%M"), "historial": [], "proxima": None}
        self.items.append(a)
        self._programar(a)
        self._guardar()
        return a

    @_protegido
    def cambiar_estado(self, id_, estado):
        a = self.obtener(id_)
        if not a:
            raise LookupError("no encuentro esa automatización")
        a["estado"] = estado
        if estado == "activa":
            self._programar(a)
        self._guardar()
        return a

    @_protegido
    def eliminar(self, id_):
        a = self.obtener(id_)
        if a:
            self.items.remove(a)
            self._guardar()
        return a

    @_protegido
    def modificar(self, id_, **cambios):
        a = self.obtener(id_)
        if not a:
            raise LookupError("no encuentro esa automatización")
        for k in ("nombre", "descripcion", "disparador", "accion", "condiciones", "prioridad"):
            if k in cambios and cambios[k] is not None:
                a[k] = cambios[k]
        self._programar(a)
        self._guardar()
        return a

    # ---------------------------------------------------------------- planificador único
    @_protegido
    def _programar(self, a):
        if a["estado"] != "activa" or a["disparador"].get("tipo") not in ("hora", "fecha", "intervalo"):
            a["proxima"] = None
            return
        t = proxima(a["disparador"])
        a["proxima"] = datetime.fromtimestamp(t).strftime("%d/%m %H:%M") if t else None
        a["_v"] = a.get("_v", 0) + 1  # las entradas antiguas de la cola quedan anuladas
        if t:
            with self.cond:
                heapq.heappush(self.cola, (t, a["id"], a["_v"]))
                self.cond.notify()

    @_protegido
    def iniciar(self):
        with self.lock:
            if self.hilo and self.hilo.is_alive():
                return
            self.parar = False
            items = list(self.items)
        for a in items:
            self._programar(a)
        self._guardar()
        bus = getattr(self.a, "bus", None)
        if bus and not self._suscrito:
            for ev in DISPARADORES[3:]:
                bus.suscribir(ev, self._evento)
            self._suscrito = True
        self.hilo = threading.Thread(target=self._bucle, daemon=True, name="automatizaciones")
        self.hilo.start()

    def detener(self):
        with self.cond:
            self.parar = True
            self.cond.notify()

    def _bucle(self):
        while True:
            with self.cond:
                while not self.parar and (not self.cola or self.cola[0][0] > time.time()):
                    espera = (self.cola[0][0] - time.time()) if self.cola else None
                    self.cond.wait(timeout=espera)  # duerme hasta la próxima (o hasta que se añada otra)
                if self.parar:
                    return
                momento, id_, version = heapq.heappop(self.cola)
            with self.lock:
                a = self.obtener(id_)
                if not a or a["estado"] != "activa" or a.get("_v") != version:
                    continue
                self._lanzar(a, "programada")
                if a["disparador"]["tipo"] == "fecha":
                    a["estado"] = "hecha"
                    a["proxima"] = None
                else:
                    self._programar(a)
                self._guardar()

    @_protegido
    def _evento(self, evento, **datos):
        for a in list(self.items):
            d = a["disparador"]
            if a["estado"] != "activa" or d.get("tipo") != evento:
                continue
            valor = str(d.get("valor") or "").lower()
            if evento in ("app_abierta", "app_cerrada") and valor and valor not in str(datos.get("nombre", "")).lower():
                continue
            if evento == "archivo_nuevo" and valor:
                if valor not in str(datos.get("carpeta", "")).lower() and valor not in str(datos.get("ruta", "")).lower():
                    continue
            if evento == "modo" and valor and valor != str(datos.get("modo", "")).lower():
                continue
            if evento == "bateria" and valor and (valor == "enchufado") != bool(datos.get("enchufado")):
                continue
            self._lanzar(a, evento, datos)

    # ---------------------------------------------------------------- ejecución
    @_protegido
    def _condiciones_ok(self, a):
        c = a.get("condiciones") or {}
        modo = self.a.modos.actual if getattr(self.a, "modos", None) else "normal"
        if modo in (c.get("no_en_modos") or []):
            return False, f"no en modo {modo}"
        if modo == "gaming" and a.get("prioridad") != "alta":
            return False, "en pausa por el modo gaming (no es esencial)"
        if c.get("solo_enchufado") and getattr(self.a.modos, "en_bateria", False):
            return False, "solo con el portátil enchufado"
        return True, ""

    def ejecutar_ahora(self, id_):
        a = self.obtener(id_)
        if not a:
            raise LookupError("no encuentro esa automatización")
        return self._lanzar(a, "manual", forzar=True)

    @_protegido
    def _lanzar(self, a, motivo, datos=None, forzar=False):
        ok, por_que = self._condiciones_ok(a)
        if not ok and not forzar:
            self._anotar(a, motivo, "omitida", por_que)
            return {"omitida": por_que}
        if a["id"] in self.en_marcha:
            self._anotar(a, motivo, "omitida", "ya se estaba ejecutando")
            return {"omitida": "ya se estaba ejecutando"}
        if len(self.en_marcha) >= 3:
            self._anotar(a, motivo, "omitida", "límite de 3 automatizaciones simultáneas")
            return {"omitida": "límite de ejecuciones simultáneas"}
        self.en_marcha.add(a["id"])
        hilo = threading.Thread(target=self._correr, args=(a, motivo, datos or {}), daemon=True, name=f"auto-{a['id']}")
        try:
            hilo.start()
        except Exception:
            self.en_marcha.discard(a["id"])
            raise
        return {"lanzada": a["nombre"]}

    def _correr(self, a, motivo, datos):
        try:
            from modulos import bajar_prioridad_hilo

            bajar_prioridad_hilo()
        except Exception:
            pass
        t0 = time.time()
        acc = a["accion"]
        try:
            if acc["tipo"] == "orden":
                texto = acc["valor"]
                if datos.get("ruta"):
                    texto += f" (archivo: {datos['ruta']})"
                self.a.procesar(texto, "automatizacion")
                res = "orden enviada"
            elif acc["tipo"] == "habilidad":
                valores = dict(acc.get("args") or {})
                if datos.get("ruta"):
                    valores.setdefault("archivo", datos["ruta"])
                r = self.a.habilidades.ejecutar(acc["valor"], valores, origen=f"automatización {a['nombre']}")
                if not r.get("ok", True):
                    raise RuntimeError(f"la habilidad falló: {json.dumps(r.get('pasos', [])[-1:], ensure_ascii=False)[:150]}")
                res = "habilidad completada"
            else:
                r = self.a.cerebro.ejecutar(acc["valor"], dict(acc.get("args") or {}))
                if isinstance(r, dict) and "error" in r:
                    raise RuntimeError(r["error"])
                res = "hecho"
            self._anotar(a, motivo, "ok", res, time.time() - t0)
        except Exception as e:
            self._anotar(a, motivo, "error", str(e)[:200], time.time() - t0)
            n = getattr(self.a, "notificador", None)
            if n:
                n.notificar("Automatización con error", f"{a['nombre']}: {str(e)[:120]}", "errores", "alta")
        finally:
            with self.lock:
                self.en_marcha.discard(a["id"])
                self._guardar()
            bus = getattr(self.a, "bus", None)
            if bus:
                bus.emitir("automatizacion_terminada", id=a["id"], nombre=a["nombre"])

    @_protegido
    def _anotar(self, a, motivo, resultado, detalle="", segundos=0.0):
        a.setdefault("historial", []).append({"fecha": datetime.now().strftime("%d/%m %H:%M"), "motivo": motivo,
                                              "resultado": resultado, "detalle": detalle, "segundos": round(segundos, 1)})
        a["historial"] = a["historial"][-25:]
        a["ultima"] = a["historial"][-1]["fecha"]
        _log(f"automatización «{a['nombre']}» ({motivo}): {resultado} {detalle}")

    @_protegido
    def resumen(self):
        return [{"id": a["id"], "nombre": a["nombre"], "estado": a["estado"], "disparador": a["disparador"], "accion": a["accion"],
                 "prioridad": a.get("prioridad"), "proxima": a.get("proxima"), "ultima": a.get("ultima"),
                 "en_marcha": a["id"] in self.en_marcha, "historial": a.get("historial", [])[-8:],
                 "descripcion": a.get("descripcion", "")} for a in self.items]
