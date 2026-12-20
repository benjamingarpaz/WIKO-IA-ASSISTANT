# -*- coding: utf-8 -*-
"""Biblioteca de habilidades de Wiko ("aprende a organizar mis descargas").

Una habilidad es una receta de pasos que SOLO usa herramientas que Wiko ya tiene (no código nuevo): así no se
ejecuta nada arbitrario. Proceso: descripción → Gemini diseña los pasos → validación (herramientas que existen,
permitidas y con parámetros correctos) → prueba en seco (simula sin tocar nada y comprueba rutas) → aprobación del
usuario → se guarda. Al usarla, cada paso pasa por las mismas confirmaciones de siempre (mover, borrar, enviar...).
Una habilidad no puede ampliar sus permisos: solo puede usar las herramientas aprobadas al crearla."""
import copy
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

CARPETA = Path(__file__).resolve().parent / "habilidades"
PROHIBIDAS = {"parada_emergencia", "modulo", "ajustes_asistente", "crear_habilidad", "usar_habilidad", "gestionar_habilidades",
              "olvidar", "notificaciones", "voz", "cambiar_modo_inseguro"}
SENSIBLES = {"archivos:mover", "archivos:eliminar", "procesos:forzar_cierre", "ejecutar_comando", "enviar_whatsapp", "enviar_email",
             "controlar_ordenador", "github:crear_incidencia", "discord:publicar", "home_assistant", "imprimir", "sistema:apagar",
             "sistema:reiniciar"}


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass


def _slug(t):
    import unicodedata

    t = "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")[:50] or "habilidad"


class Habilidades:
    def __init__(self, cerebro):
        self.cerebro = cerebro
        CARPETA.mkdir(exist_ok=True)
        self.lock = threading.Lock()

    # ---------------------------------------------------------------- almacenamiento
    def _ruta(self, sid):
        return CARPETA / f"{sid}.json"

    def todas(self):
        res = []
        for f in sorted(CARPETA.glob("*.json")):
            try:
                res.append(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                pass
        return res

    def obtener(self, nombre_o_id):
        sid = _slug(nombre_o_id)
        if self._ruta(sid).exists():
            return json.loads(self._ruta(sid).read_text(encoding="utf-8"))
        n = _slug(nombre_o_id)
        for h in self.todas():  # por nombre parecido
            if n in h["id"] or h["id"] in n or n in _slug(h["nombre"]):
                return h
        return None

    def guardar(self, h):
        with self.lock:
            self._ruta(h["id"]).write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")

    def eliminar(self, sid):
        p = self._ruta(sid)
        if p.exists():
            p.unlink()

    def duplicar(self, sid):
        h = copy.deepcopy(self.obtener(sid))
        h["id"] = _slug(h["id"] + "_copia")
        h["nombre"] += " (copia)"
        h["estado"] = "desactivada"
        h["historial"] = []
        h["creada"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.guardar(h)
        return h

    def exportar(self, sid, destino):
        h = self.obtener(sid)
        Path(destino).write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
        return destino

    def importar(self, ruta):
        h = json.loads(Path(ruta).read_text(encoding="utf-8"))
        errores = self.validar(h)
        if errores:
            raise ValueError("habilidad no válida: " + "; ".join(errores))
        h["estado"] = "desactivada"  # una importada nunca empieza activa: hay que revisarla
        h["permisos"] = self._permisos(h["pasos"])
        self.guardar(h)
        return h

    # ---------------------------------------------------------------- diseño y validación
    def _herramientas(self):
        from cerebro import declaraciones

        return {d["name"]: d for d in declaraciones(self.cerebro.asignaturas)}

    @staticmethod
    def _clave_permiso(paso):
        h = paso.get("herramienta", "")
        acc = (paso.get("args") or {}).get("accion")
        return f"{h}:{acc}" if acc else h

    def _permisos(self, pasos):
        return sorted({self._clave_permiso(p) for p in pasos})

    def validar(self, h):
        decl = self._herramientas()
        errores = []
        if not h.get("pasos"):
            errores.append("no tiene pasos")
        for i, p in enumerate(h.get("pasos", []), 1):
            nombre = p.get("herramienta")
            if nombre in PROHIBIDAS:
                errores.append(f"paso {i}: {nombre} no se permite en habilidades")
                continue
            d = decl.get(nombre)
            if not d:
                errores.append(f"paso {i}: la herramienta {nombre} no existe")
                continue
            props = d.get("parameters", {}).get("properties", {})
            for k in (p.get("args") or {}):
                if k not in props:
                    errores.append(f"paso {i}: {nombre} no tiene el parámetro {k}")
            for req in d.get("parameters", {}).get("required", []):
                if req not in (p.get("args") or {}):
                    errores.append(f"paso {i}: a {nombre} le falta {req}")
            for k, v in (p.get("args") or {}).items():
                enum = props.get(k, {}).get("enum")
                if enum and isinstance(v, str) and "{" not in v and v not in enum:
                    errores.append(f"paso {i}: {k}={v} no es válido ({', '.join(enum[:8])})")
        return errores

    def disenar(self, descripcion):
        """Gemini diseña los pasos usando solo las herramientas existentes. Devuelve el borrador (sin guardar)."""
        decl = {k: v for k, v in self._herramientas().items() if k not in PROHIBIDAS}
        resumen = "\n".join(f"- {k}: {v['description'][:160]} | parámetros: {json.dumps(v.get('parameters', {}).get('properties', {}), ensure_ascii=False)[:400]}"
                            for k, v in decl.items())
        esquema = {"type": "object", "properties": {
            "nombre": {"type": "string"}, "descripcion": {"type": "string"},
            "parametros": {"type": "array", "items": {"type": "string"}, "description": "datos variables que pedirá al usarla, p. ej. carpeta"},
            "pasos": {"type": "array", "items": {"type": "object", "properties": {
                "herramienta": {"type": "string"}, "args_json": {"type": "string", "description": "argumentos en JSON; usa {parametro} para lo variable"},
                "explicacion": {"type": "string"}}, "required": ["herramienta", "args_json", "explicacion"]}},
            "imposible": {"type": "string", "description": "si no se puede hacer con estas herramientas, por qué"}},
            "required": ["nombre", "descripcion", "pasos"]}
        prompt = (f"Diseña una HABILIDAD reutilizable para el asistente Wiko (PC Windows de Benjamin, estudiante): «{descripcion}».\n"
                  "Usa SOLO estas herramientas, en orden, con argumentos válidos. Las rutas pueden empezar por escritorio/, descargas/, "
                  "documentos/, imagenes/ o uni/. Mínimo de pasos necesario. Si algo no se puede, dilo en 'imposible'.\n\n" + resumen)
        r = self.cerebro.g.generar(self.cerebro._modelo_tarea("estudio"), {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json", "responseSchema": esquema}}, timeout=90)
        d = json.loads("".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought")))
        pasos = []
        for p in d.get("pasos", []):
            try:
                args = json.loads(p.get("args_json") or "{}")
            except Exception:
                args = {}
            pasos.append({"herramienta": p["herramienta"], "args": args, "explicacion": p.get("explicacion", "")})
        h = {"id": _slug(d.get("nombre") or descripcion), "nombre": d.get("nombre") or descripcion[:40],
             "descripcion": d.get("descripcion") or descripcion, "peticion_original": descripcion,
             "parametros": d.get("parametros", []), "pasos": pasos, "estado": "borrador",
             "creada": datetime.now().strftime("%Y-%m-%d %H:%M"), "historial": [], "imposible": d.get("imposible")}
        h["permisos"] = self._permisos(pasos)
        h["sensibles"] = [x for x in h["permisos"] if x in SENSIBLES or x.split(":")[0] in SENSIBLES]
        h["dependencias"] = sorted({p["herramienta"] for p in pasos})
        return h

    def prueba_en_seco(self, h, valores=None):
        """Simula la habilidad sin ejecutar nada: rellena parámetros y comprueba que las rutas de origen existen."""
        informe = []
        for i, p in enumerate(h["pasos"], 1):
            args = self._rellenar(p.get("args") or {}, valores or {})
            nota = ""
            if p["herramienta"] == "archivos" and args.get("ruta") and "{" not in str(args.get("ruta")):
                try:
                    from sistema_win import resolver

                    ruta = resolver(args["ruta"], self.cerebro.cfg.get("carpeta_uni"))
                    if args.get("accion") in ("listar", "copiar", "mover", "renombrar", "eliminar", "abrir") and not ruta.exists():
                        nota = " ⚠ no existe ahora"
                except Exception as e:
                    nota = f" ⚠ {e}"
            marca = " (pedirá confirmación)" if self._clave_permiso(p) in SENSIBLES or p["herramienta"] in SENSIBLES else ""
            informe.append(f"{i}. {p.get('explicacion') or p['herramienta']} → {p['herramienta']} {json.dumps(args, ensure_ascii=False)}{marca}{nota}")
        return informe

    @staticmethod
    def _rellenar(args, valores):
        def r(v):
            if isinstance(v, str):
                return re.sub(r"\{(\w+)\}", lambda m: str(valores.get(m.group(1), m.group(0))), v)
            if isinstance(v, list):
                return [r(x) for x in v]
            if isinstance(v, dict):
                return {k: r(x) for k, x in v.items()}
            return v
        return {k: r(v) for k, v in args.items()}

    # ---------------------------------------------------------------- ejecución
    def ejecutar(self, nombre, valores=None, origen="usuario"):
        h = self.obtener(nombre)
        if not h:
            raise LookupError(f"no tengo ninguna habilidad «{nombre}»")
        if h.get("estado") != "activa":
            raise PermissionError(f"la habilidad «{h['nombre']}» está {h.get('estado')}; actívala primero")
        faltan = [p for p in h.get("parametros", []) if p not in (valores or {})]
        if faltan:
            return {"faltan_parametros": faltan, "instruccion": "Pregunta al usuario estos datos y vuelve a llamar."}
        permitidos = set(h.get("permisos", []))
        resultados, ok = [], True
        t0 = time.time()
        for i, p in enumerate(h["pasos"], 1):
            if self._clave_permiso(p) not in permitidos:  # nunca más permisos de los aprobados
                resultados.append(f"{i}: bloqueado (permiso no aprobado)")
                ok = False
                break
            args = self._rellenar(p.get("args") or {}, valores or {})
            try:
                r = self.cerebro.ejecutar(p["herramienta"], args)
            except Exception as e:
                r = {"error": str(e)}
            resultados.append({"paso": i, "herramienta": p["herramienta"], "resultado": r})
            if isinstance(r, dict) and "error" in r:
                ok = False
                break
        h.setdefault("historial", []).append({"fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "origen": origen,
                                              "ok": ok, "segundos": round(time.time() - t0, 1)})
        h["historial"] = h["historial"][-30:]
        self.guardar(h)
        return {"habilidad": h["nombre"], "ok": ok, "pasos": resultados}
