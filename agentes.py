# -*- coding: utf-8 -*-
"""Equipo de agentes de Wiko. Wiko es el coordinador; los especialistas solo existen mientras trabajan.

- Cada agente tiene su forma de pensar (instrucciones) y SOLO las herramientas de su oficio.
- El coordinador (el cerebro de Wiko) elige agente al llamar a la herramienta: no hace falta otra llamada a la IA.
- Un solo agente cuando basta. Varios: colaboran en cadena (el segundo recibe solo el resultado del primero) o, si
  son partes independientes, en paralelo (como mucho 2 a la vez). Al final una revisión une, resuelve contradicciones
  y da UNA respuesta.
- Se ejecuta como tarea del motor (segundo plano, prioridad baja, pausa/cancelación, límites y registro)."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

AGENTES = {
    "programador": {
        "nombre": "Programador", "icono": "</>",
        "rol": "Eres el PROGRAMADOR del equipo de Wiko: desarrollo, depuración y análisis de código (Java, Python, SQL, R, web). "
               "Lees los archivos reales antes de opinar, das la causa concreta de los errores y propones el arreglo exacto. "
               "Puedes crear archivos de código nuevos; nunca borras ni sobrescribes sin confirmación.",
        "herramientas": ["buscar_archivos", "leer_archivo", "archivos", "abrir_programa", "ejecutar_comando", "mirar_pantalla",
                         "buscar_respuesta", "portapapeles", "github"],
    },
    "investigador": {
        "nombre": "Investigador", "icono": "⌕",
        "rol": "Eres el INVESTIGADOR del equipo de Wiko: buscas información actual, contrastas varias fuentes, distingues hechos de "
               "opiniones y citas de dónde sale cada dato.",
        "herramientas": ["buscar_respuesta", "buscar_archivos", "leer_archivo", "estudiar", "archivos"],
    },
    "analista": {
        "nombre": "Analista", "icono": "▤",
        "rol": "Eres el ANALISTA del equipo de Wiko: analizas documentos, datos, tablas y gráficos con rigor. Haces las cuentas con "
               "herramientas (nunca de cabeza), indicas supuestos y das conclusiones claras.",
        "herramientas": ["leer_archivo", "buscar_archivos", "estudiar", "calcular_nota", "universidad", "portapapeles", "archivos"],
    },
    "tecnico": {
        "nombre": "Técnico", "icono": "⚙",
        "rol": "Eres el TÉCNICO del equipo de Wiko: diagnosticas y resuelves problemas del ordenador Windows (lentitud, programas "
               "colgados, red, sonido, errores). Primero mides (procesos, rendimiento, pantalla), luego explicas la causa y propones "
               "la solución más segura. Lo que cambie el sistema siempre pide confirmación.",
        "herramientas": ["procesos", "rendimiento", "ventanas", "mirar_pantalla", "ejecutar_comando", "sistema", "archivos", "buscar_respuesta"],
    },
    "asistente": {
        "nombre": "Asistente personal", "icono": "◷",
        "rol": "Eres el ASISTENTE PERSONAL del equipo de Wiko: organizas el tiempo y las tareas de Benjamin (estudiante de Ingeniería "
               "de la Salud en la UBU): planes de estudio, recordatorios, eventos, prioridades y automatizaciones.",
        "herramientas": ["consultar_memoria", "recordar", "editar_recuerdo", "recordatorio", "crear_evento", "universidad",
                         "crear_automatizacion", "notas_rapidas", "calcular_nota"],
    },
}


def _texto(r):
    partes = (r.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    return " ".join(p.get("text", "") for p in partes if "text" in p and not p.get("thought")).strip()


class Equipo:
    def __init__(self, asistente):
        self.a = asistente
        self.activos = {}  # agente -> tarea visible en el panel
        self.historial = []
        self._lock = threading.RLock()
        self._activos_contador = {}

    def _decl(self, nombres):
        from cerebro import declaraciones

        c = self.a.cerebro
        return [d for d in declaraciones(c.asignaturas) if d["name"] in nombres and c.permitida(d["name"])]

    def correr_agente(self, agente, encargo, contexto="", tarea=None, pasos_max=6):
        """Un agente trabaja hasta terminar su encargo. Recibe solo el encargo y el contexto necesario."""
        info = AGENTES[agente]
        c = self.a.cerebro
        with self._lock:
            self._activos_contador[agente] = self._activos_contador.get(agente, 0) + 1
            self.activos[agente] = encargo[:80]
        try:
            sistema = (info["rol"] + f"\nFecha: {__import__('datetime').datetime.now():%d/%m/%Y %H:%M}. Responde en español de España. "
                       "Trabaja con las herramientas, comprueba resultados y termina con un informe breve y concreto para el coordinador.")
            historia = [{"role": "user", "parts": [{"text": f"ENCARGO: {encargo}" + (f"\n\nCONTEXTO DEL EQUIPO:\n{contexto}" if contexto else "")}]}]
            herramientas = self._decl(info["herramientas"])
            for _ in range(pasos_max):
                if tarea:
                    tarea.punto_de_control()
                cuerpo = {"systemInstruction": {"parts": [{"text": sistema}]}, "contents": historia,
                          "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500}}
                if herramientas:
                    cuerpo["tools"] = [{"functionDeclarations": herramientas}]
                r = c.llamar(cuerpo, "ordenes")
                partes = (r.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                if not partes:
                    break
                historia.append({"role": "model", "parts": partes})
                llamadas = [p["functionCall"] for p in partes if "functionCall" in p]
                if not llamadas:
                    return _texto(r)
                resp = []
                for ll in llamadas:
                    nombre, args = ll.get("name"), ll.get("args") or {}
                    if nombre not in info["herramientas"]:
                        res = {"error": "esa herramienta no es de tu oficio"}
                    else:
                        try:
                            res = c.ejecutar(nombre, args)
                        except Exception as e:
                            res = {"error": str(e)}
                    res = res if isinstance(res, dict) else {"resultado": res}
                    if tarea:
                        tarea.anotar(f"[{info['nombre']}] {nombre} → {json.dumps(res, ensure_ascii=False)[:90]}")
                    resp.append({"functionResponse": {"name": nombre, "response": {"resultado": res}}})
                historia.append({"role": "user", "parts": resp})
            return "No he terminado dentro del límite de pasos."
        finally:
            with self._lock:
                restantes = self._activos_contador.get(agente, 1) - 1
                if restantes > 0:
                    self._activos_contador[agente] = restantes
                else:
                    self._activos_contador.pop(agente, None)
                    self.activos.pop(agente, None)

    def trabajar(self, objetivo, agentes, modo="cadena", tarea=None):
        """Coordina: un agente, varios en cadena o en paralelo, y una revisión final que da una sola respuesta."""
        # No ejecutar dos veces al mismo especialista dentro de una única colaboración.
        agentes = list(dict.fromkeys(x for x in agentes if x in AGENTES))[:3] or ["asistente"]
        if tarea:
            tarea.plan = [f"{AGENTES[x]['nombre']}" for x in agentes] + (["Revisión del coordinador"] if len(agentes) > 1 else [])
        informes = {}
        if len(agentes) == 1:
            informes[agentes[0]] = self.correr_agente(agentes[0], objetivo, tarea=tarea)
        elif modo == "paralelo":
            with ThreadPoolExecutor(max_workers=2) as ex:
                futuros = {x: ex.submit(self.correr_agente, x, f"{objetivo}\n(Tu parte: lo que corresponde a tu especialidad.)", "", tarea)
                           for x in agentes}
                informes = {x: f.result() for x, f in futuros.items()}
        else:  # cadena: cada uno recibe solo los informes anteriores
            contexto = ""
            for x in agentes:
                informes[x] = self.correr_agente(x, objetivo, contexto, tarea)
                contexto += f"\n[{AGENTES[x]['nombre']}]: {informes[x][:3000]}"
        if len(informes) == 1:
            final = next(iter(informes.values()))
        else:
            if tarea:
                tarea.punto_de_control()
                tarea.anotar("Revisión del coordinador")
            juntos = "\n\n".join(f"### {AGENTES[k]['nombre']}\n{v[:4000]}" for k, v in informes.items())
            r = self.a.cerebro.llamar({"contents": [{"role": "user", "parts": [{"text":
                f"Eres Wiko, coordinador. Objetivo: {objetivo}\nInformes de tu equipo:\n{juntos}\n\nRevisa, resuelve las contradicciones "
                "(di cuál es más fiable y por qué si importa) y da UNA respuesta final clara y breve en español para Benjamin."}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500}}, "ordenes")
            final = _texto(r)
        with self._lock:
            self.historial.append({"objetivo": objetivo[:120], "agentes": agentes, "modo": modo})
            self.historial = self.historial[-30:]
        return final, informes
