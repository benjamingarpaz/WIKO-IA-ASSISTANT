# -*- coding: utf-8 -*-
"""Motor de tareas autónomas de Wiko.

Cada tarea: comprende el objetivo → hace un plan → elige herramientas → ejecuta (en serie, o en paralelo cuando
se puede) → verifica → informa. Se puede pausar, reanudar y cancelar; tiene límite de tiempo y de pasos,
corre con prioridad baja y deja registro de cada acción. Lo irreversible sigue pidiendo confirmación."""
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from modulos import bajar_prioridad_hilo

PROHIBIDAS_EN_TAREA = {"tarea_autonoma", "gestionar_tareas", "ajustes_asistente", "cambiar_modo", "parada_emergencia"}


class Cancelada(Exception):
    pass


class Tarea:
    _n = 0

    def __init__(self, objetivo, tipo, limite_s, pasos_max):
        Tarea._n += 1
        self.id = Tarea._n
        self.objetivo, self.tipo = objetivo, tipo
        self.estado = "en curso"
        self.plan, self.registro = [], []
        self.resultado = ""
        self.inicio = time.time()
        self.limite_s, self.pasos_max = limite_s, pasos_max
        self.cancelar = threading.Event()
        self.continuar = threading.Event()
        self.continuar.set()

    def anotar(self, texto):
        self.registro.append((datetime.now().strftime("%H:%M:%S"), texto[:300]))

    def punto_de_control(self):
        """Entre paso y paso: respeta pausa, cancelación y límite de tiempo."""
        while not self.continuar.wait(0.5):
            if self.cancelar.is_set():
                break
        if self.cancelar.is_set():
            raise Cancelada()
        if time.time() - self.inicio > self.limite_s:
            raise TimeoutError(f"superado el límite de {self.limite_s // 60} minutos")

    def resumen(self):
        return {"id": self.id, "objetivo": self.objetivo, "tipo": self.tipo, "estado": self.estado, "plan": self.plan,
                "registro": self.registro[-12:], "resultado": self.resultado[:400],
                "minutos": round((time.time() - self.inicio) / 60, 1)}


class Motor:
    def __init__(self, asistente):
        self.a = asistente
        self.tareas = []
        self.lock = threading.Lock()

    @property
    def cfg(self):
        return self.a.cfg

    def _notificar(self, titulo, texto, cat="tareas", prio="normal"):
        n = getattr(self.a, "notificador", None)
        if n:
            n.notificar(titulo, texto, cat, prio)

    def activas(self):
        return [t for t in self.tareas if t.estado in ("en curso", "pausada")]

    def _equipo(self, t):
        final, _informes = self.a.equipo.trabajar(t.objetivo, getattr(t, "agentes", None) or ["asistente"],
                                                  getattr(t, "modo_equipo", "cadena"), t)
        t.resultado = final
        if self.a.ui:
            self.a.ui.mensaje("wiko", final)
        self.a.comandos.decir(final[:600])

    def lanzar(self, objetivo, tipo="general", **extra):
        if len(self.activas()) >= int(self.cfg.get("tareas_simultaneas", 2)):
            raise RuntimeError("ya hay demasiadas tareas en marcha; espere a que termine alguna o cancélela")
        pasos = int(self.a.modos.ajustes().get("pasos", 5)) * 2 if getattr(self.a, "modos", None) else 10
        t = Tarea(objetivo, tipo, int(self.cfg.get("tareas_limite_min", 10)) * 60, min(20, max(6, pasos)))
        for k, v in extra.items():
            setattr(t, k, v)
        with self.lock:
            self.tareas.append(t)
            self.tareas = self.tareas[-30:]
        threading.Thread(target=self._correr, args=(t,), daemon=True, name=f"tarea-{t.id}").start()
        self._ui()
        return t

    def _ui(self):
        ui = getattr(self.a, "ui", None)
        if ui is not None:
            ui.tareas_cambiadas()

    def _correr(self, t):
        bajar_prioridad_hilo()
        t.anotar(f"Objetivo: {t.objetivo}")
        try:
            {"investigacion": self._investigar, "equipo": self._equipo}.get(t.tipo, self._general)(t)
            t.estado = "hecha"
            t.anotar("Terminada.")
            if not getattr(self.a.ui, "visible", True):  # solo avisa si no estás mirando el panel
                self._notificar("Tarea completada", t.resultado[:160] or t.objetivo)
        except Cancelada:
            t.estado = "cancelada"
            t.anotar("Cancelada por el usuario.")
        except Exception as e:
            t.estado = "error"
            t.anotar(f"Error: {e}")
            t.resultado = f"No he podido terminarla: {e}"
            self._notificar("Tarea con error", f"{t.objetivo[:60]}: {e}", "errores", "alta")
            self.a.comandos.decir(f"La tarea «{t.objetivo[:60]}» ha fallado, {self.cfg.get('tratamiento', 'señor')}: {str(e)[:100]}.")
        finally:
            _log(f"tarea {t.id} ({t.estado}): " + " | ".join(x[1] for x in t.registro[-6:]))
            self._ui()
            bus = getattr(self.a, "bus", None)
            if bus:
                bus.emitir("tarea_terminada", id=t.id, estado=t.estado, objetivo=t.objetivo)

    # ------------------------------------------------------------------ control
    def buscar(self, id_=None):
        if id_:
            return next((t for t in self.tareas if t.id == int(id_)), None)
        act = self.activas()
        return act[-1] if act else None

    def pausar(self, id_=None):
        t = self.buscar(id_)
        if not t or t.estado != "en curso":
            return None
        t.continuar.clear()
        t.estado = "pausada"
        t.anotar("Pausada.")
        self._ui()
        return t

    def reanudar(self, id_=None):
        t = self.buscar(id_)
        if not t or t.estado != "pausada":
            return None
        t.estado = "en curso"
        t.continuar.set()
        t.anotar("Reanudada.")
        self._ui()
        return t

    def cancelar(self, id_=None):
        t = self.buscar(id_)
        if not t or t.estado not in ("en curso", "pausada"):
            return None
        t.cancelar.set()
        t.continuar.set()
        self._ui()
        return t

    def cancelar_todas(self):
        n = 0
        for t in self.activas():
            t.cancelar.set()
            t.continuar.set()
            n += 1
        self._ui()
        return n

    # ------------------------------------------------------------------ IA
    def _gemini(self, cuerpo, tarea="ordenes", timeout=90):
        c = self.a.cerebro
        if tarea == "busqueda":
            return c.g.generar(c._modelo(), cuerpo, timeout=timeout)
        if tarea == "estudio":
            return c.g.generar(c._modelo_tarea("estudio"), cuerpo, timeout=timeout)
        return c.llamar(cuerpo, "ordenes")

    @staticmethod
    def _texto(r):
        partes = (r.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        return " ".join(p.get("text", "") for p in partes if "text" in p and not p.get("thought")).strip()

    def _json(self, prompt):
        r = self._gemini({"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                          "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}})
        t = self._texto(r)
        t = re.sub(r"^```(json)?|```$", "", t.strip()).strip()
        return json.loads(t)

    # ------------------------------------------------------------------ investigación con informe
    def _investigar(self, t):
        hoy = datetime.now().strftime("%d/%m/%Y")
        plan = self._json(f"Hoy es {hoy}. Objetivo de investigación del usuario (estudiante de Ingeniería de la Salud en Burgos): "
                          f"«{t.objetivo}». Devuelve JSON {{\"titulo\": título corto del informe, \"subpreguntas\": "
                          f"[3 a 5 preguntas concretas e independientes que, juntas, cubren el tema]}}.")
        subs = [s for s in plan.get("subpreguntas", []) if isinstance(s, str)][:5] or [t.objetivo]
        titulo = str(plan.get("titulo") or t.objetivo)[:80]
        t.plan = [f"Buscar: {s}" for s in subs] + ["Contrastar fuentes", "Redactar el informe", "Verificar y guardar en Documentos"]
        self._ui()
        t.punto_de_control()

        def buscar(sub):
            t.punto_de_control()
            r = self._gemini({"contents": [{"role": "user", "parts": [{"text": f"Hoy es {hoy}. Responde con datos concretos y "
                                                                                 f"actuales, en español: {sub}"}]}],
                              "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0.2}}, "busqueda")
            cand = (r.get("candidates") or [{}])[0]
            fuentes = []
            for ch in cand.get("groundingMetadata", {}).get("groundingChunks", []):
                w = ch.get("web", {})
                if w.get("uri") and w not in fuentes:
                    fuentes.append({"titulo": w.get("title", ""), "url": w["uri"]})
            t.anotar(f"Buscado «{sub[:60]}»: {len(fuentes)} fuentes")
            self._ui()
            return {"pregunta": sub, "respuesta": self._texto(r), "fuentes": fuentes[:6]}

        # las búsquedas son independientes: en paralelo (como mucho 3 a la vez)
        with ThreadPoolExecutor(max_workers=min(3, len(subs))) as ex:
            hallazgos = list(ex.map(buscar, subs))
        t.punto_de_control()
        if not any(h["respuesta"] for h in hallazgos):
            raise RuntimeError("las búsquedas no han devuelto nada")
        t.anotar("Contrastando fuentes y redactando…")
        self._ui()
        fuentes = []
        for h in hallazgos:
            for f in h["fuentes"]:
                if f["url"] not in [x["url"] for x in fuentes]:
                    fuentes.append(f)
        lista = "\n".join(f"[{i + 1}] {f['titulo']} — {f['url']}" for i, f in enumerate(fuentes))
        material = "\n\n".join(f"### {h['pregunta']}\n{h['respuesta']}" for h in hallazgos)
        r = self._gemini({"contents": [{"role": "user", "parts": [{"text":
            f"Redacta en español un informe en Markdown titulado «{titulo}» para Benjamin Garcia, a partir SOLO de este material "
            f"de búsqueda. Estructura: # título, fecha {hoy}, ## Resumen (5 líneas), ## Desarrollo (apartados ###), "
            f"## Contraste de fuentes (en qué coinciden, en qué difieren y qué es incierto), ## Conclusiones, ## Fuentes. "
            f"Cita las fuentes con [n] usando esta lista y cópiala tal cual al final:\n{lista or '(sin fuentes)'}\n\n"
            f"MATERIAL:\n{material}"}]}], "generationConfig": {"temperature": 0.3, "maxOutputTokens": 6000}}, "estudio", timeout=150)
        informe = self._texto(r)
        t.punto_de_control()
        # verificación: que tenga contenido y fuentes
        if len(informe) < 400 or "#" not in informe:
            raise RuntimeError("el informe ha salido incompleto")
        if fuentes and "http" not in informe:
            informe += "\n\n## Fuentes\n" + "\n".join(f"{i + 1}. [{f['titulo']}]({f['url']})" for i, f in enumerate(fuentes))
        try:
            from sistema_win import carpetas_conocidas

            docs = carpetas_conocidas()["documentos"]
        except Exception:
            docs = Path.home() / "Documents"
        carpeta = docs / "Wiko" / "Informes"
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = re.sub(r'[\\/:*?"<>|]', "", titulo)[:70].strip() or "Informe"
        ruta = carpeta / f"{datetime.now():%Y-%m-%d} {nombre}.md"
        i = 2
        while ruta.exists():
            ruta = carpeta / f"{datetime.now():%Y-%m-%d} {nombre} ({i}).md"
            i += 1
        ruta.write_text(informe, encoding="utf-8")
        t.anotar(f"Guardado en {ruta}")
        t.resultado = f"Informe «{titulo}» guardado en Documentos > Wiko > Informes ({len(fuentes)} fuentes)."
        c = self.a.comandos
        c.ultimo_archivo = str(ruta)
        c.extras.pedir_confirmacion(f"Informe sobre {titulo} guardado en Documentos, Wiko, Informes. ¿Lo abro?",
                                    lambda: c.abrir(str(ruta)))

    # ------------------------------------------------------------------ tarea general con herramientas
    def _general(self, t):
        from cerebro import declaraciones

        c = self.a.cerebro
        try:
            p = self._json(f"Objetivo del usuario en su PC Windows: «{t.objetivo}». Devuelve JSON {{\"plan\": [pasos cortos en orden, máximo 8]}}.")
            t.plan = [str(x) for x in p.get("plan", [])][:8]
        except Exception:
            t.plan = [t.objetivo]
        self._ui()
        herramientas = [d for d in declaraciones(c.asignaturas) if d["name"] not in PROHIBIDAS_EN_TAREA and c.permitida(d["name"])]
        historia = [{"role": "user", "parts": [{"text": f"TAREA AUTÓNOMA en segundo plano. Objetivo: {t.objetivo}\nPlan: "
                                                        + "; ".join(t.plan) + "\nEjecútalo paso a paso con las herramientas, comprueba "
                                                        "cada resultado y corrige si falla. Si algo queda esperando confirmación del "
                                                        "usuario, sigue con lo demás. Al terminar, responde con un resumen de 1-2 frases."}]}]
        sistema = c._sistema()
        for paso in range(t.pasos_max):
            t.punto_de_control()
            r = c.llamar({"systemInstruction": {"parts": [{"text": sistema}]}, "contents": historia,
                          "tools": [{"functionDeclarations": herramientas}],
                          "generationConfig": {"temperature": 0.2, "maxOutputTokens": 800}}, "ordenes")
            partes = (r.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            if not partes:
                break
            historia.append({"role": "model", "parts": partes})
            llamadas = [x["functionCall"] for x in partes if "functionCall" in x]
            if not llamadas:
                t.resultado = self._texto(r) or "Hecho."
                self.a.comandos.decir(t.resultado)
                return
            resp = []
            for ll in llamadas:
                t.punto_de_control()
                nombre, args = ll.get("name"), ll.get("args") or {}
                try:
                    res = c.ejecutar(nombre, args) if nombre not in PROHIBIDAS_EN_TAREA else {"error": "no permitido en una tarea"}
                except Exception as e:
                    res = {"error": str(e)}
                res = res if isinstance(res, dict) else {"resultado": res}
                t.anotar(f"{nombre}({json.dumps(args, ensure_ascii=False)[:80]}) → {json.dumps(res, ensure_ascii=False)[:100]}")
                if hasattr(self.a, "registrar_accion"):
                    self.a.registrar_accion(f"[tarea {t.id}] {nombre}", "error" not in res)
                resp.append({"functionResponse": {"name": nombre, "response": {"resultado": res}}})
                self._ui()
            historia.append({"role": "user", "parts": resp})
        t.resultado = "He llegado al máximo de pasos permitido."
        raise RuntimeError("demasiados pasos sin terminar")


def _log(m):
    try:
        from jarvis import log

        log(m)
    except Exception:
        pass
