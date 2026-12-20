# -*- coding: utf-8 -*-
"""Panel holográfico de Wiko (pywebview): núcleo con ondas de voz, chat editable, menú lateral con conversaciones,
automatizaciones, memoria, integraciones, modos, monitor del sistema y configuración.

Rendimiento: la ventana solo pide datos mientras está visible, al ritmo que marque el modo (2 s normal,
15 s en gaming); las animaciones se apagan en gaming, con batería o desde Ajustes, y no corre nada si está oculta."""
import json
import sys
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent


class UI:
    """Puente asistente → ventana. Si no hay ventana, todo es inocuo."""

    def __init__(self):
        self.ventana = None
        self.visible = True
        self.pendientes = []  # mensajes antes de que la ventana esté lista
        self.estado_actual = ("escuchando", "Escuchando")
        self.modo_actual = ("normal", {})
        self.lock = threading.Lock()
        self.js_ocupado_desde = None

    def _js(self, codigo):
        """Nunca bloquea a quien llama: si la ventana se atasca, Wiko sigue oyendo y hablando."""
        if self.ventana is None:
            return
        import queue

        if not hasattr(self, "_cola"):
            self._cola = queue.Queue(maxsize=300)
            threading.Thread(target=self._enviar_js, daemon=True).start()
        try:
            self._cola.put_nowait(codigo)
        except queue.Full:
            pass  # ventana colgada: se descartan actualizaciones, no la voz

    def _enviar_js(self):
        import time

        avisado = False
        while True:
            codigo = self._cola.get()
            t0 = self.js_ocupado_desde = time.time()
            try:
                self.ventana.evaluate_js(codigo)
            except Exception:
                pass
            self.js_ocupado_desde = None
            if time.time() - t0 > 8 and not avisado:
                avisado = True
                try:
                    from jarvis import log, volcar_hilos

                    log(f"la ventana tardó {time.time() - t0:.0f} s en responder")
                    volcar_hilos("ventana lenta")
                except Exception:
                    pass

    def mensaje(self, rol, texto, ding=False):
        with self.lock:
            self.pendientes.append((rol, texto, {"ding": ding}))
            self.pendientes = self.pendientes[-80:]
        self._js(f"agregar({json.dumps(rol)}, {json.dumps(texto)}, {json.dumps({'ding': ding})})")

    def estado(self, clase, texto):
        self.estado_actual = (clase, texto)
        self._js(f"estado({json.dumps(clase)}, {json.dumps(texto)})")

    def modo(self, modo, ajustes):
        aj = {k: v for k, v in ajustes.items() if k != "prompt"}
        self.modo_actual = (modo, aj)
        self._js(f"aplicarModo({json.dumps(modo)}, {json.dumps(aj, ensure_ascii=False)})")

    def accion(self, hora, texto, ok):
        if self.visible:
            self._js(f"nuevaAccion({json.dumps(hora)}, {json.dumps(texto)}, {json.dumps(ok)})")

    def notificacion(self, titulo, texto, categoria, prioridad, duracion):
        self._js(f"notificar({json.dumps(titulo)}, {json.dumps(texto)}, {json.dumps(categoria)}, {json.dumps(prioridad)}, {int(duracion)})")

    def tareas_cambiadas(self):
        if self.visible:
            self._js("tareasCambiadas && tareasCambiadas()")

    def agente(self, activo, texto=""):
        self._js(f"agente({json.dumps(bool(activo))}, {json.dumps(texto)})")

    def ocultar_para_agente(self, ocultar):
        """Mientras Wiko usa la pantalla, minimiza su ventana para no taparse a sí mismo."""
        self.agente(ocultar, "Wiko está usando el ordenador… (diga «para» o pulse Parar)")
        if self.ventana is not None:
            try:
                if ocultar:
                    self._estaba_visible = self.visible
                    self.ventana.hide()
                elif getattr(self, "_estaba_visible", True):
                    self.ventana.show()
            except Exception:
                pass

    def aviso_clave(self, mostrar):
        self._js(f"mostrarAviso({json.dumps(bool(mostrar))})")

    def colgada(self, segundos=20):
        import time

        d = self.js_ocupado_desde
        return bool(d and time.time() - d > segundos)

    def mostrar(self):
        if self.ventana is not None:
            try:
                self.ventana.show()
                self.ventana.restore()
                self.visible = True
                self._js("visibilidad(true)")
            except Exception:
                pass

    def ocultar(self):
        if self.ventana is not None:
            try:
                self.ventana.hide()
                self.visible = False
            except Exception:
                pass


def _hwnd(titulo):
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.user32.FindWindowW(None, titulo) or None


def opacidad_ventana(titulo, porcentaje):
    """Transparencia real de la ventana (Win32, capa con alfa)."""
    h = _hwnd(titulo)
    if not h:
        return False
    import ctypes

    u = ctypes.windll.user32
    GWL_EXSTYLE, WS_EX_LAYERED, LWA_ALPHA = -20, 0x80000, 0x2
    u.SetWindowLongW(h, GWL_EXSTYLE, u.GetWindowLongW(h, GWL_EXSTYLE) | WS_EX_LAYERED)
    return bool(u.SetLayeredWindowAttributes(h, 0, int(255 * max(30, min(100, porcentaje)) / 100), LWA_ALPHA))


class API:
    """Funciones que llama el JavaScript de la ventana. Todo botón del panel termina en una de estas."""

    def __init__(self, asistente):
        # con "_" delante: pywebview no recorre al asistente entero (eso congelaba la ventana)
        self._a = asistente
        self.compacto = False

    # ---------------------------------------------------------------- conversación
    def enviar(self, texto):
        threading.Thread(target=self._a.procesar, args=(texto, "escrito"), daemon=True).start()

    def hablar(self):
        self._a.escuchar_ya()

    def pausar(self):
        self._a.alternar_pausa()

    def parar_agente(self):
        self._a.parar_agente()

    def parada(self):
        self._a.parada_emergencia()

    def callar(self):
        self._a.voz.callar()

    def mudo(self, valor):
        self._a.voz.mudo = bool(valor)
        if valor:
            self._a.voz.callar()
        return self._a.voz.mudo

    def guardar_clave(self, clave):
        return self._a.guardar_clave_gemini(clave)

    def guardar_clave_reserva(self, clave):
        return self._a.guardar_clave_reserva(clave)

    def abrir(self, que):
        self._a.abrir_especial(que)

    def conversaciones(self, consulta=""):
        from memoria import HISTORIAL, buscar_conversaciones

        if consulta.strip():
            return buscar_conversaciones(consulta, maximo=40, dias=3650)
        from datetime import datetime

        res = []
        try:
            for linea in HISTORIAL.read_text(encoding="utf-8", errors="ignore").splitlines()[-60:]:
                e = json.loads(linea)
                res.append({"cuando": datetime.fromtimestamp(e.get("ts", 0)).strftime("%d/%m %H:%M"), "dijo": e.get("t", "")})
        except Exception:
            pass
        return list(reversed(res))

    def borrar_historial(self):
        from memoria import HISTORIAL

        try:
            HISTORIAL.unlink()
        except FileNotFoundError:
            pass
        self._a.registrar_accion("historial de conversaciones borrado (desde la ventana)")
        return True

    # ---------------------------------------------------------------- estado en vivo (solo se pide con la ventana visible)
    def estado_vivo(self):
        a = self._a
        clase, texto = a.ui.estado_actual
        oido = a.oido
        return {
            "clase": clase, "texto": texto, "nivel": int(getattr(oido, "nivel", 0)),
            "hablando": a.voz.hablando.is_set(), "mudo": a.voz.mudo,
            "micro": "en pausa" if oido.pausado.is_set() else ("conversación" if __import__("time").time() < oido.sesion_hasta else "esperando el nombre"),
            "conexion": a.cerebro.conexion, "modelo": a.cerebro.modelo_activo(), "modo": a.modos.actual,
            "tareas": len(a.tareas.activas()) if a.tareas else 0,
            "whisper": "en memoria" if getattr(getattr(oido, "whisper", None), "cargado", False) else "liberado",
        }

    def acciones(self):
        return list(self._a.acciones)[-25:]

    def notificaciones_recientes(self):
        return list(self._a.notificador.historial)[-20:]

    # ---------------------------------------------------------------- monitor
    def monitor(self):
        a = self._a
        m = a.monitor
        datos = {"ahora": m.muestra(con_gpu=True) if m else None, "resumen": m.resumen(60) if m else {},
                 "modulos": a.gestor.informe()}
        w = getattr(a.oido, "whisper", None)
        if w is not None and getattr(w, "ram_mb", None) is not None:
            a.gestor.medido("whisper", f"{w.ram_mb:.0f} MB RAM al cargar ({getattr(w, 'nombre_modelo', '?')} en "
                                       f"{'gráfica' if getattr(w, 'dispositivo', '') == 'cuda' else 'CPU'}); ahora {'en memoria' if w.cargado else 'liberado'}")
        return datos

    def modulo(self, mid, valor):
        self._a.gestor.activar(mid, bool(valor))
        self._a.modulo_cambiado(mid, bool(valor))
        self._a.aplicar_modo(self._a.modos.actual, self._a.modos.ajustes())
        self._a.registrar_accion(f"módulo {mid} {'activado' if valor else 'desactivado'}")
        return True

    # ---------------------------------------------------------------- modos
    def modos(self):
        return self._a.modos.lista()

    def cambiar_modo(self, modo):
        self._a.modos.cambiar(modo)
        self._a.registrar_accion(f"modo {modo}")
        return True

    # ---------------------------------------------------------------- tareas y automatizaciones
    def tareas(self):
        t = self._a.tareas
        return [x.resumen() for x in reversed(t.tareas)] if t else []

    def tarea(self, accion, id_=None):
        t = self._a.tareas
        if not t:
            return False
        if accion == "cancelar_todas":
            return t.cancelar_todas()
        r = getattr(t, accion)(id_)
        return bool(r)

    def lanzar_tarea(self, objetivo, tipo):
        try:
            t = self._a.tareas.lanzar(objetivo, tipo)
            return {"id": t.id}
        except Exception as e:
            return {"error": str(e)}

    def automatizaciones(self):
        ex = self._a.comandos.extras
        from datetime import datetime

        rec = []
        try:
            for d in ex.plan.items:
                rec.append({"cuando": datetime.fromtimestamp(d["cuando"]).strftime("%d/%m %H:%M"), "texto": d["texto"], "tipo": d["tipo"]})
        except Exception:
            pass
        return {"aprendidas": [{"frase": k, "ordenes": v} for k, v in getattr(ex.mem, "aprendido", {}).items()], "recordatorios": rec}

    def olvidar_orden(self, frase):
        ex = self._a.comandos.extras
        if frase in ex.mem.aprendido:
            del ex.mem.aprendido[frase]
            ex.mem.ruta_aprendido.write_text(json.dumps(ex.mem.aprendido, ensure_ascii=False, indent=1), encoding="utf-8")
        return True

    # ---------------------------------------------------------------- memoria
    def recuerdos(self):
        return list(reversed(self._a.cerebro.recuerdos.items))

    def recuerdo_nuevo(self, texto, categoria):
        return self._a.cerebro.recuerdos.recordar(texto, categoria)["id"]

    def recuerdo_editar(self, id_, texto, hecho):
        self._a.cerebro.recuerdos.editar(id_, texto or None, hecho=hecho)
        return True

    def recuerdo_borrar(self, id_):
        self._a.cerebro.recuerdos.borrar(id_)
        return True

    # ---------------------------------------------------------------- integraciones (las credenciales entran, nunca salen)
    def integraciones(self):
        i = self._a.integraciones
        return i.lista() if i else []

    def integracion_credencial(self, iid, valor, campos=None):
        try:
            estado = self._a.integraciones.guardar_credencial(iid, valor, campos or None)
            self._a.registrar_accion(f"integración {iid} conectada")
            return {"estado": estado}
        except Exception as e:
            return {"error": str(e)}

    def integracion_ajuste(self, iid, activa=None, permisos=None):
        cambios = {}
        if activa is not None:
            cambios["activa"] = bool(activa)
        if permisos is not None:
            cambios["permisos"] = list(permisos)
        self._a.integraciones.ajustar(iid, **cambios)
        return True

    def integracion_desconectar(self, iid):
        self._a.integraciones.desconectar(iid)
        self._a.registrar_accion(f"integración {iid} desconectada")
        return True

    def conectar_spotify(self):
        self.enviar("conecta Spotify")

    # ---------------------------------------------------------------- módulos avanzados: estado común
    def paneles(self):
        a = self._a
        act = {
            "agentes": bool(a.equipo and a.equipo.activos) or bool(a.tareas and any(t.tipo == "equipo" for t in a.tareas.activas())),
            "iniciativa": False, "portapapeles": bool(a.portapapeles and a.portapapeles.hilo and a.portapapeles.hilo.is_alive()),
            "buscador": bool(a.buscador and a.buscador.trabajando),
            "habilidades": False, "automatizaciones": bool(a.automatizaciones and a.automatizaciones.en_marcha),
        }
        return {m: {"activo": a.gestor.activo(m), "estado": a.gestor.estado.get(m, ""), "actividad": act[m]} for m in act}

    # ---------------------------------------------------------------- equipo de agentes
    def agentes(self):
        from agentes import AGENTES

        e = self._a.equipo
        return {"agentes": [{"id": k, "nombre": v["nombre"], "icono": v["icono"], "rol": v["rol"].split(":", 1)[-1].split(".")[0].strip(),
                             "herramientas": v["herramientas"], "trabajando": (e.activos.get(k) if e else None)} for k, v in AGENTES.items()],
                "historial": list(reversed(e.historial))[:15] if e else []}

    def lanzar_equipo(self, objetivo, agentes, modo):
        try:
            t = self._a.tareas.lanzar(objetivo, "equipo", agentes=agentes or ["asistente"], modo_equipo=modo or "cadena")
            return {"id": t.id}
        except Exception as e:
            return {"error": str(e)}

    # ---------------------------------------------------------------- iniciativa
    def iniciativa(self):
        i = self._a.iniciativa
        return i.estado() if i else {"nivel": 0, "silenciados": [], "aprendizaje": {}, "historial": []}

    def iniciativa_nivel(self, n):
        self._a.cambiar_ajuste("iniciativa_nivel", int(n))
        return True

    def iniciativa_reiniciar(self):
        if self._a.iniciativa:
            self._a.iniciativa.reiniciar_aprendizaje()
        return True

    # ---------------------------------------------------------------- portapapeles
    def portapapeles(self, consulta="", categoria=None, favoritos=False):
        P = self._a.portapapeles
        if not P:
            return {"items": [], "descartados": 0}
        res = P.buscar(consulta, categoria or None, None, favoritos, 80)
        return {"items": [{**x, "vista": P.vista(x, 220)} for x in res], "descartados": P.descartados, "motivo": P.ultimo_motivo,
                "categorias": P.resumen_categorias(), "maximo": P.maximo, "excluidas": P.excluidas()}

    def portapapeles_accion(self, accion, id_=None, valor=None):
        P = self._a.portapapeles
        if accion == "recuperar":
            P.recuperar(id_)
        elif accion == "favorito":
            P.favorito(id_, valor)
        elif accion == "borrar":
            P.borrar(id_)
        elif accion == "borrar_todo":
            P.borrar(None)
            self._a.registrar_accion("historial del portapapeles borrado")
        elif accion == "maximo":
            self._a.cambiar_ajuste("portapapeles_maximo", int(valor))
        elif accion == "excluir":
            self._a.cambiar_ajuste("portapapeles_excluir", [x.strip().lower() for x in str(valor).split(",") if x.strip()])
        return True

    # ---------------------------------------------------------------- buscador
    def buscador(self, consulta="", tipo=None, dias=None):
        b = self._a.buscador
        if not b:
            return {"resultados": [], "info": {}}
        res = b.buscar(consulta, [tipo] if tipo else None, None, float(dias) if dias else None, None, True, None, 40) if (consulta or tipo or dias) else []
        return {"resultados": res, "info": b.info()}

    def buscador_accion(self, accion):
        b = self._a.buscador
        if accion == "reindexar":
            threading.Thread(target=b.indexar, daemon=True).start()
        elif accion == "borrar":
            b.borrar_indice()
        return True

    def abrir_ruta(self, ruta):
        self._a.comandos.abrir(ruta)
        return True

    def abrir_carpeta_de(self, ruta):
        self._a.comandos.abrir(str(Path(ruta).parent))
        return True

    # ---------------------------------------------------------------- habilidades
    def habilidades(self):
        H = self._a.habilidades
        return [{**h, "prueba": H.prueba_en_seco(h)} for h in H.todas()] if H else []

    def habilidad_accion(self, accion, sid):
        H = self._a.habilidades
        h = H.obtener(sid)
        if not h:
            return {"error": "no existe"}
        if accion in ("activar", "desactivar"):
            if accion == "activar" and H.validar(h):
                return {"error": "no es válida: " + "; ".join(H.validar(h))}
            h["estado"] = "activa" if accion == "activar" else "desactivada"
            H.guardar(h)
        elif accion == "duplicar":
            H.duplicar(sid)
        elif accion == "eliminar":
            H.eliminar(sid)
            self._a.registrar_accion(f"habilidad {h['nombre']} eliminada")
        elif accion == "ejecutar":
            threading.Thread(target=lambda: self._a.ui.mensaje("sistema", str(H.ejecutar(sid, {}, "panel"))[:400]), daemon=True).start()
        elif accion == "exportar":
            import webview

            r = self._a.ui.ventana.create_file_dialog(webview.SAVE_DIALOG, save_filename=f"{sid}.json")
            if r:
                H.exportar(sid, r if isinstance(r, str) else r[0])
        return {"ok": True}

    def habilidad_editar(self, sid, nombre, descripcion, pasos_json):
        """Editar los pasos la deja desactivada hasta que se vuelva a activar (una habilidad no se amplía sola)."""
        H = self._a.habilidades
        h = H.obtener(sid)
        try:
            pasos = json.loads(pasos_json)
        except Exception as e:
            return {"error": f"JSON no válido: {e}"}
        h2 = dict(h, nombre=nombre or h["nombre"], descripcion=descripcion or h["descripcion"], pasos=pasos)
        errores = H.validar(h2)
        if errores:
            return {"error": "; ".join(errores[:5])}
        if pasos != h["pasos"]:
            h2["estado"] = "desactivada"
            h2["permisos"] = H._permisos(pasos)
        H.guardar(h2)
        return {"ok": True, "estado": h2["estado"]}

    def habilidad_importar(self):
        import webview

        r = self._a.ui.ventana.create_file_dialog(webview.OPEN_DIALOG, file_types=("Habilidad (*.json)",))
        if not r:
            return {"ok": False}
        try:
            h = self._a.habilidades.importar(r[0])
            return {"ok": True, "nombre": h["nombre"]}
        except Exception as e:
            return {"error": str(e)}

    # ---------------------------------------------------------------- automatizaciones
    def automatizaciones_lista(self):
        P = self._a.automatizaciones
        return P.resumen() if P else []

    def automatizacion_accion(self, accion, id_):
        P = self._a.automatizaciones
        if accion in ("pausar", "reanudar"):
            P.cambiar_estado(id_, "pausada" if accion == "pausar" else "activa")
        elif accion == "ejecutar":
            return P.ejecutar_ahora(id_)
        elif accion == "eliminar":
            P.eliminar(id_)
            self._a.registrar_accion("automatización eliminada")
        return {"ok": True}

    def automatizacion_guardar(self, datos, id_=None):
        P = self._a.automatizaciones
        disp = {"tipo": datos.get("disparador")}
        for k in ("valor", "dias", "cada_min"):
            if datos.get(k):
                disp[k] = datos[k]
        accion = {"tipo": "habilidad" if datos.get("habilidad") else "orden", "valor": datos.get("habilidad") or datos.get("orden")}
        try:
            if id_:
                P.modificar(id_, nombre=datos.get("nombre"), disparador=disp, accion=accion,
                            prioridad="alta" if datos.get("esencial") else "normal")
            else:
                P.crear(datos.get("nombre") or "Sin nombre", disp, accion, datos.get("descripcion", ""),
                        prioridad="alta" if datos.get("esencial") else "normal")
            return {"ok": True}
        except Exception as e:
            return {"error": str(e)}

    # ---------------------------------------------------------------- notificaciones
    def notif_conf(self):
        from notificaciones import CATEGORIAS

        return {"conf": self._a.notificador.conf, "categorias": CATEGORIAS}

    def notif_ajustar(self, cambios):
        self._a.notificador.ajustar(cambios)
        return True

    def notif_probar(self):
        self._a.notificador.recientes.clear()
        return self._a.notificador.notificar("Prueba", "Así se verán los avisos de Wiko.", "avisos", "alta")

    # ---------------------------------------------------------------- ajustes y ventana
    def ajuste(self, nombre, valor):
        self._a.cambiar_ajuste(nombre, valor)
        if nombre == "opacidad":
            self.opacidad(valor)
        elif nombre == "posicion":
            self.posicion(valor)
        return True

    def opacidad(self, valor):
        return opacidad_ventana(self._a.cfg.get("nombre", "Wiko"), int(valor))

    def posicion(self, donde):
        v = self._a.ui.ventana
        try:
            import webview

            pant = webview.screens[0]
            w, h = v.width, v.height
            x = {"izquierda": 10, "derecha": pant.width - w - 10, "centro": (pant.width - w) // 2}.get(donde, (pant.width - w) // 2)
            y = 10 if donde != "centro" else (pant.height - h) // 2
            v.move(x, y)
            return True
        except Exception:
            return False

    def modo_compacto(self, activar):
        v = self._a.ui.ventana
        self.compacto = bool(activar)
        try:
            v.resize(400, 600) if activar else v.resize(1040, 700)
        except Exception:
            pass
        return self.compacto

    def pantalla_completa(self):
        try:
            self._a.ui.ventana.toggle_fullscreen()
        except Exception:
            pass

    def minimizar(self):
        try:
            self._a.ui.ventana.minimize()
        except Exception:
            pass

    def ocultar_panel(self):
        """Desactiva el panel: se oculta y deja de pedir datos y de animar. Vuelve desde el icono de la bandeja."""
        self._a.ui.ocultar()

    def estado_inicial(self):
        a, cfg = self._a, self._a.cfg
        clase, texto = a.ui.estado_actual
        return {
            "nombre": cfg.get("nombre", "Wiko"),
            "gemini": bool(cfg.get("gemini_api_key")),
            "local": a.cerebro.local.elegir() if a.cerebro.local.listo else "",
            "cerebro": cfg.get("cerebro", "auto"),
            "ajustes": {k: cfg.get(k, d) for k, d in (
                ("respuestas_cortas", True), ("interrumpir_al_hablar", True), ("respetar_llamadas", True),
                ("respetar_audio", True), ("pausa_juegos", True), ("siempre_visible", False), ("voz_emocional", True),
                ("volumen_voz", 100), ("velocidad_voz", "+0%"), ("animaciones", True), ("ahorro_bateria", True),
                ("supervision_intervalo_s", 30), ("guardar_historial", True), ("sonidos", True), ("tema", "cian"),
                ("efectos", 70), ("tamano", 100), ("opacidad", 100), ("posicion", "centro"))},
            "voz_gemini": cfg.get("motor_voz", "edge") == "gemini",
            "nivel_voz": a.comandos.discrecion.nivel,
            "modo": a.ui.modo_actual[0], "modo_ajustes": a.ui.modo_actual[1],
            "mensajes": [list(m) for m in a.ui.pendientes],
            "acciones": list(a.acciones)[-25:],
            "clase": clase, "estado": texto,
        }


PANTALLA_CARGA = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#05080f;color:#cfe8ff;font-family:'Segoe UI',sans-serif;overflow:hidden;user-select:none}
.c{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;
   border:1px solid #13324d;box-sizing:border-box;border-radius:14px;background:radial-gradient(circle at 50% 40%,#0b1a2b,#05080f 70%)}
.anillo{width:92px;height:92px;border-radius:50%;border:3px solid #0f2a40;border-top-color:#3fb6ff;border-right-color:#3fb6ff88;
   animation:g 1.1s linear infinite;box-shadow:0 0 28px #3fb6ff33}
@keyframes g{to{transform:rotate(360deg)}}
h1{margin:0;font-weight:300;letter-spacing:8px;font-size:26px;color:#e8f6ff}
#e{font-size:13px;color:#8fb6d6;min-height:18px;text-align:center;padding:0 24px}
.barra{width:260px;height:4px;background:#0f2a40;border-radius:4px;overflow:hidden}
#b{height:100%;width:5%;background:linear-gradient(90deg,#3fb6ff,#7dd8ff);transition:width .5s}
.error #e{color:#ff9a8a}.error .anillo{border-top-color:#ff6b5b;border-right-color:#ff6b5b88;animation-duration:3s}
</style></head><body><div class="c" id="c"><div class="anillo"></div><h1>{{NOMBRE}}</h1>
<div class="barra"><div id="b"></div></div><div id="e">Arrancando…</div></div>
<script>function etapa(t,p,err){document.getElementById('e').textContent=t;document.getElementById('b').style.width=p+'%';
document.getElementById('c').className='c'+(err?' error':'');}</script></body></html>"""


def _seguir_carga(asistente, ventana, carga):
    """Pantalla de carga: enseña en qué paso va y abre la interfaz cuando todo funciona (micrófono y Whisper listos)."""
    import json as _json
    import time

    t0 = time.time()
    oido = asistente.oido
    listo_mic = None
    ultimo = None

    def poner(texto, pct, err=False):
        nonlocal ultimo
        if (texto, pct, err) != ultimo:
            ultimo = (texto, pct, err)
            try:
                carga.evaluate_js(f"etapa({_json.dumps(texto)},{pct},{'true' if err else 'false'})")
            except Exception:
                pass

    time.sleep(0.6)
    while True:
        w = getattr(oido, "whisper", None)
        etapa = getattr(oido, "etapa", "Arrancando…")
        error = getattr(oido, "error_arranque", None)
        if getattr(oido, "mic_abierto_desde", None) and not listo_mic:
            listo_mic = time.time()
        if listo_mic:
            whisper_listo = not w or not getattr(w, "cargando", False) or getattr(w, "esperando_ventana", False)
            if whisper_listo or time.time() - listo_mic > 60:
                poner("Todo listo", 100)
                time.sleep(0.4)
                break
            poner("Cargando Whisper en la gráfica (el oído preciso)…", 75)
        elif error and etapa.startswith("No he podido"):
            poner(etapa + " Puede escribirme en la ventana.", 100, True)
            time.sleep(6)
            break
        else:
            pct = {"Preparando": 10, "Cargando el reconocimiento": 25, "Buscando el micrófono": 55}
            poner(etapa, next((v for k, v in pct.items() if etapa.startswith(k)), 40 if not error else 50), bool(error))
        if time.time() - t0 > 150:  # pase lo que pase, no se queda en la pantalla de carga
            break
        time.sleep(0.3)
    try:
        ventana.show()
        asistente.ui.visible = True
    except Exception:
        pass
    try:
        carga.destroy()
    except Exception:
        pass
    ev = getattr(asistente, "ventana_lista", None)
    if ev is not None:  # ya se ve la ventana: ahora sí se puede cargar Whisper en la gráfica
        threading.Timer(2, ev.set).start()
    if getattr(oido, "error_arranque", None) and not getattr(oido, "mic_abierto_desde", None):
        asistente.ui.mensaje("sistema", f"⚠ No he podido abrir el micrófono: {oido.error_arranque}. "
                                        "Revise que el micrófono está conectado y vuelva a abrir Wiko. Mientras, puede escribirme.")


def lanzar(asistente, al_cerrar_ocultar=True):
    """Crea la ventana y arranca el bucle de la interfaz (bloquea el hilo principal)."""
    import webview

    cfg = asistente.cfg
    api = API(asistente)
    con_carga = cfg.get("pantalla_carga", True)
    ventana = webview.create_window(
        cfg.get("nombre", "Wiko"), str(BASE / "interfaz.html"), js_api=api,
        width=1040, height=700, min_size=(380, 520), on_top=cfg.get("siempre_visible", False),
        background_color="#05080f", text_select=True, hidden=con_carga)
    asistente.ui.ventana = ventana
    if con_carga:
        asistente.ui.visible = False
        carga = webview.create_window("Wiko", html=PANTALLA_CARGA.replace("{{NOMBRE}}", cfg.get("nombre", "Wiko")),
                                      width=440, height=300, frameless=True, easy_drag=True, on_top=True,
                                      background_color="#05080f")
        threading.Thread(target=_seguir_carga, args=(asistente, ventana, carga), daemon=True).start()

    def al_mostrarse():
        if cfg.get("opacidad", 100) < 100:
            api.opacidad(cfg["opacidad"])
        if cfg.get("posicion", "centro") != "centro":
            api.posicion(cfg["posicion"])

    ventana.events.shown += al_mostrarse
    if al_cerrar_ocultar:
        def al_cerrar():
            if getattr(asistente, "saliendo", False):
                return True
            try:
                ventana.hide()
                asistente.ui.visible = False
            except Exception:
                return True
            return False  # no cerrar: sigue en la bandeja

        ventana.events.closing += al_cerrar
    try:  # (eventos de pywebview 4.3+)
        ventana.events.minimized += lambda: setattr(asistente.ui, "visible", False)
        ventana.events.restored += lambda: setattr(asistente.ui, "visible", True)
    except Exception:
        pass
    webview.start(debug=False)
