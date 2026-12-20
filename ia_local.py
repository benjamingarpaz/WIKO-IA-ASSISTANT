# -*- coding: utf-8 -*-
"""Modelos locales con Ollama (https://ollama.com), gratis y sin internet.
Traduce las peticiones en formato Gemini (las que ya usa el cerebro) a Ollama y la respuesta de vuelta,
así el cerebro puede usar uno u otro sin cambiar nada más."""
import json
import re
import time
import threading

import requests

URL = "http://127.0.0.1:11434"
# modelos locales buenos con herramientas, del más recomendable al menos (se usa el primero que tenga instalado)
PREFERENCIA = ["qwen3", "qwen2.5", "llama3.2", "llama3.1", "mistral-nemo", "mistral", "gemma3"]
PREFERENCIA_VISION = ["qwen2.5vl", "llava", "gemma3", "llama3.2-vision", "minicpm-v"]


class NoSoportado(Exception):
    """La petición necesita algo que el modelo local no tiene (búsqueda en Google, PDF, audio)."""


class Ollama:
    def __init__(self, cfg):
        self.cfg = cfg
        self.url = cfg.get("ollama_url", URL).rstrip("/")
        self._modelos = None
        self._visto = 0
        self._lock = threading.RLock()

    def modelos(self):
        # Una sola consulta de catálogo por ventana de caché, incluso con varios agentes.
        with self._lock:
            if self._modelos is not None and time.time() - self._visto < 120:
                return list(self._modelos)
            try:
                r = requests.get(self.url + "/api/tags", timeout=1.5)
                r.raise_for_status()
                self._modelos = [m["name"] for m in r.json().get("models", [])]
            except Exception:
                self._modelos = []
            self._visto = time.time()
            return list(self._modelos)

    @property
    def listo(self):
        return bool(self.modelos())

    def elegir(self, vision=False):
        conf = self.cfg.get("modelo_local_vision" if vision else "modelo_local", "auto")
        disp = self.modelos()
        if conf and conf != "auto":
            return conf
        for pref in (PREFERENCIA_VISION if vision else PREFERENCIA):
            for m in disp:
                if m.split(":")[0] == pref or m.startswith(pref):
                    return m
        return disp[0] if disp and not vision else None

    # ------------------------------------------------------------------ traducción
    @staticmethod
    def _mensajes(cuerpo):
        msgs = []
        sis = cuerpo.get("systemInstruction", {}).get("parts", [])
        if sis:
            msgs.append({"role": "system", "content": "\n".join(p.get("text", "") for p in sis)})
        for c in cuerpo.get("contents", []):
            rol = "assistant" if c.get("role") == "model" else "user"
            texto, imagenes, llamadas = [], [], []
            for p in c.get("parts", []):
                if p.get("thought"):
                    continue
                if "text" in p:
                    texto.append(p["text"])
                elif "inline_data" in p or "inlineData" in p:
                    d = p.get("inline_data") or p.get("inlineData")
                    if not str(d.get("mime_type") or d.get("mimeType", "")).startswith("image/"):
                        raise NoSoportado("archivo no compatible con el modelo local")
                    imagenes.append(d["data"])
                elif "functionCall" in p:
                    llamadas.append({"function": {"name": p["functionCall"]["name"], "arguments": p["functionCall"].get("args", {})}})
                elif "functionResponse" in p:
                    fr = p["functionResponse"]
                    msgs.append({"role": "tool", "tool_name": fr["name"], "content": json.dumps(fr.get("response", {}), ensure_ascii=False)})
            if texto or imagenes or llamadas:
                m = {"role": rol, "content": "\n".join(texto)}
                if imagenes:
                    m["images"] = imagenes
                if llamadas:
                    m["tool_calls"] = llamadas
                msgs.append(m)
        return msgs

    def generar(self, modelo, cuerpo, timeout=60):
        herramientas = []
        for t in cuerpo.get("tools", []):
            if "google_search" in t or "googleSearch" in t:
                raise NoSoportado("la búsqueda en Google solo va con Gemini")
            for d in t.get("functionDeclarations", []):
                herramientas.append({"type": "function", "function": {
                    "name": d["name"], "description": d.get("description", ""),
                    "parameters": d.get("parameters", {"type": "object", "properties": {}})}})
        gc = cuerpo.get("generationConfig", {})
        datos = {"model": modelo, "messages": self._mensajes(cuerpo), "stream": False, "think": False,
                 "keep_alive": self.cfg.get("ollama_keep_alive", "10m"),
                 "options": {"temperature": gc.get("temperature", 0.3), "num_predict": gc.get("maxOutputTokens", 800)}}
        if herramientas:
            datos["tools"] = herramientas
        if gc.get("responseSchema"):
            datos["format"] = gc["responseSchema"]
        elif gc.get("responseMimeType") == "application/json":
            datos["format"] = "json"
        r = requests.post(self.url + "/api/chat", json=datos, timeout=timeout)
        if r.status_code == 400 and "think" in r.text:  # modelos que no admiten la opción think
            datos.pop("think", None)
            r = requests.post(self.url + "/api/chat", json=datos, timeout=timeout)
        if r.status_code != 200:
            raise RuntimeError(f"Ollama {r.status_code}: {r.text[:200]}")
        msg = r.json().get("message", {})
        partes = []
        texto = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
        if texto:
            partes.append({"text": texto})
        for tc in msg.get("tool_calls") or []:
            f = tc.get("function", {})
            args = f.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            partes.append({"functionCall": {"name": f.get("name"), "args": args}})
        return {"candidates": [{"content": {"role": "model", "parts": partes}}], "proveedor": "local"}
