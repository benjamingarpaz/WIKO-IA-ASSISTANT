# -*- coding: utf-8 -*-
"""Integraciones externas de Wiko. Cada una: estado de conexión, configuración propia (config["integraciones"][id]),
interruptor, permisos (lectura / escritura) y credenciales cifradas con DPAPI (secretos.py).
Escribir (crear incidencias, encender cosas, publicar en Discord) siempre pasa por la confirmación del usuario."""
import requests

import secretos

INTEGRACIONES = {
    "spotify":   {"nombre": "Spotify", "credencial": None, "permisos": ["leer", "controlar"], "como": "Di «conecta Spotify»."},
    "gmail":     {"nombre": "Gmail", "credencial": None, "permisos": ["redactar"], "como": "Usa tu Gmail del navegador; Wiko redacta y pregunta antes de enviar."},
    "calendar":  {"nombre": "Google Calendar", "credencial": None, "permisos": ["crear eventos"], "como": "Abre el evento rellenado; tú pulsas Guardar."},
    "navegador": {"nombre": "Navegador web", "credencial": None, "permisos": ["abrir webs", "buscar"], "como": "Usa tu navegador predeterminado."},
    "tiempo":    {"nombre": "El tiempo", "credencial": None, "permisos": ["leer"], "como": "Servicio meteorológico público (sin cuenta)."},
    "github":    {"nombre": "GitHub", "credencial": "github_token", "permisos": ["leer", "escribir"],
                  "como": "Crea un token en github.com > Settings > Developer settings > Fine-grained tokens y pégalo aquí."},
    "home_assistant": {"nombre": "Home Assistant", "credencial": "ha_token", "permisos": ["leer", "controlar"],
                       "como": "Pon la dirección (p. ej. http://homeassistant.local:8123) y un token de larga duración (tu perfil > Seguridad).",
                       "campos": ["url"]},
    "discord":   {"nombre": "Discord", "credencial": "discord_webhook", "permisos": ["abrir", "publicar"],
                  "como": "Abre la app. Para publicar en un canal: Ajustes del canal > Integraciones > Webhooks > Copiar URL, y pégala aquí."},
}
DOMINIOS_HA_SEGUROS = {"light", "switch", "media_player", "scene", "fan", "script", "input_boolean", "climate", "cover"}


class Integraciones:
    def __init__(self, cfg, guardar_config=None, spotify=None):
        self.cfg = cfg
        self.guardar_config = guardar_config
        self.spotify = spotify  # función que devuelve el objeto Spotify

    def conf(self, iid):
        return self.cfg.get("integraciones", {}).get(iid, {})

    def activa(self, iid):
        return self.conf(iid).get("activa", True)

    def permitido(self, iid, permiso):
        return permiso in self.conf(iid).get("permisos", INTEGRACIONES[iid]["permisos"])

    def ajustar(self, iid, **cambios):
        todo = dict(self.cfg.get("integraciones", {}))
        todo[iid] = {**todo.get(iid, {}), **cambios}
        self.cfg["integraciones"] = todo
        if self.guardar_config:
            self.guardar_config({"integraciones": todo})

    def guardar_credencial(self, iid, valor, campos=None):
        cred = INTEGRACIONES[iid]["credencial"]
        if not cred:
            raise ValueError("esta integración no necesita credencial")
        secretos.guardar(cred, valor.strip())
        if campos:
            self.ajustar(iid, **campos)
        return self.estado(iid)

    def desconectar(self, iid):
        cred = INTEGRACIONES[iid]["credencial"]
        if cred:
            secretos.borrar(cred)

    def _token(self, iid):
        cred = INTEGRACIONES[iid]["credencial"]
        return secretos.obtener(cred) if cred else ""

    def estado(self, iid):
        if not self.activa(iid):
            return "desactivada"
        if iid == "spotify":
            try:
                sp = self.spotify() if self.spotify else None
                return "conectada" if sp and sp.conectado else "sin conectar"
            except Exception:
                return "sin conectar"
        if iid in ("gmail", "calendar", "navegador", "tiempo"):
            return "disponible"
        return "conectada" if secretos.tiene(INTEGRACIONES[iid]["credencial"]) else "sin conectar"

    def lista(self):
        return [{"id": k, "nombre": v["nombre"], "estado": self.estado(k), "activa": self.activa(k), "como": v["como"],
                 "permisos": v["permisos"], "permisos_activos": [p for p in v["permisos"] if self.permitido(k, p)],
                 "necesita_credencial": bool(v["credencial"]), "campos": {c: self.conf(k).get(c, "") for c in v.get("campos", [])}}
                for k, v in INTEGRACIONES.items()]

    def _comprobar(self, iid, permiso):
        if not self.activa(iid):
            raise PermissionError(f"la integración {INTEGRACIONES[iid]['nombre']} está desactivada")
        if not self.permitido(iid, permiso):
            raise PermissionError(f"no tengo permiso para {permiso} en {INTEGRACIONES[iid]['nombre']}")
        if INTEGRACIONES[iid]["credencial"] and not self._token(iid):
            raise PermissionError(f"{INTEGRACIONES[iid]['nombre']} no está conectada. {INTEGRACIONES[iid]['como']}")

    # ------------------------------------------------------------------ GitHub
    def _gh(self, metodo, ruta, **kw):
        r = requests.request(metodo, "https://api.github.com" + ruta, timeout=15,
                             headers={"Authorization": f"Bearer {self._token('github')}", "Accept": "application/vnd.github+json",
                                      "X-GitHub-Api-Version": "2022-11-28"}, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"GitHub {r.status_code}: {r.json().get('message', '')[:120]}")
        return r.json() if r.content else {}

    def github(self, accion, repo="", titulo="", cuerpo=""):
        self._comprobar("github", "escribir" if accion == "crear_incidencia" else "leer")
        if accion == "repos":
            return {"repos": [{"nombre": x["full_name"], "privado": x["private"], "actualizado": x["pushed_at"][:10]}
                              for x in self._gh("GET", "/user/repos", params={"sort": "pushed", "per_page": 10})]}
        if accion == "notificaciones":
            return {"notificaciones": [{"repo": n["repository"]["full_name"], "titulo": n["subject"]["title"], "tipo": n["subject"]["type"]}
                                       for n in self._gh("GET", "/notifications", params={"per_page": 10})]}
        if accion == "incidencias":
            ruta = f"/repos/{repo}/issues" if repo else "/issues"
            return {"incidencias": [{"repo": i.get("repository", {}).get("full_name", repo), "n": i["number"], "titulo": i["title"]}
                                    for i in self._gh("GET", ruta, params={"state": "open", "per_page": 10})]}
        if accion == "ultimos_commits":
            if not repo:
                raise ValueError("dime de qué repositorio")
            return {"commits": [{"mensaje": c["commit"]["message"].splitlines()[0], "fecha": c["commit"]["author"]["date"][:10]}
                                for c in self._gh("GET", f"/repos/{repo}/commits", params={"per_page": 5})]}
        if accion == "crear_incidencia":
            if not (repo and titulo):
                raise ValueError("faltan el repositorio o el título")
            i = self._gh("POST", f"/repos/{repo}/issues", json={"title": titulo, "body": cuerpo})
            return {"creada": i.get("html_url")}
        raise ValueError("acción de GitHub desconocida")

    # ------------------------------------------------------------------ Home Assistant
    def _ha(self, metodo, ruta, **kw):
        url = self.conf("home_assistant").get("url", "").rstrip("/")
        if not url:
            raise PermissionError("falta la dirección de Home Assistant")
        r = requests.request(metodo, url + "/api" + ruta, timeout=10,
                             headers={"Authorization": f"Bearer {self._token('home_assistant')}"}, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Home Assistant {r.status_code}")
        return r.json() if r.content else {}

    def home_assistant_estados(self, buscar=""):
        self._comprobar("home_assistant", "leer")
        b = buscar.lower()
        res = []
        for e in self._ha("GET", "/states"):
            nombre = e.get("attributes", {}).get("friendly_name", e["entity_id"])
            if not b or b in nombre.lower() or b in e["entity_id"]:
                res.append({"id": e["entity_id"], "nombre": nombre, "estado": e["state"]})
        return {"entidades": res[:25]}

    def home_assistant_servicio(self, entidad, servicio):
        self._comprobar("home_assistant", "controlar")
        dominio = entidad.split(".")[0]
        if dominio not in DOMINIOS_HA_SEGUROS:
            raise PermissionError(f"por seguridad no controlo dispositivos de tipo {dominio} (cerraduras, alarmas…)")
        self._ha("POST", f"/services/{dominio}/{servicio}", json={"entity_id": entidad})
        return {"hecho": f"{servicio} {entidad}"}

    # ------------------------------------------------------------------ Discord
    def discord_publicar(self, mensaje):
        self._comprobar("discord", "publicar")
        r = requests.post(self._token("discord"), json={"content": mensaje[:1900]}, timeout=10)
        if r.status_code >= 400:
            raise RuntimeError(f"Discord {r.status_code}")
        return {"publicado": True}
