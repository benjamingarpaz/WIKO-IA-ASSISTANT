# -*- coding: utf-8 -*-
"""Las herramientas que puede usar el cerebro de Wiko (lo que la IA sabe que puede hacer) y en qué temas se usan."""

# ---------------------------------------------------------------- herramientas que puede usar el cerebro


def declaraciones(asignaturas):
    A = {"type": "string", "enum": asignaturas, "description": "Asignatura"}
    S = lambda d, **kw: {"type": "string", "description": d, **kw}  # noqa: E731
    N = lambda d: {"type": "number", "description": d}  # noqa: E731
    B = lambda d: {"type": "boolean", "description": d}  # noqa: E731

    def f(nombre, desc, props=None, req=None):
        d = {"name": nombre, "description": desc}
        if props:
            d["parameters"] = {"type": "object", "properties": props, "required": req or []}
        return d

    return [
        f("abrir_tema", "Abre el PDF de un tema de una asignatura de la universidad.", {"asignatura": A, "tema": N("Número de tema")}, ["asignatura", "tema"]),
        f("abrir_apuntes", "Abre el PDF de apuntes / libro completo de una asignatura.", {"asignatura": A}, ["asignatura"]),
        f("abrir_carpeta", "Abre una carpeta: la de una asignatura o escritorio/descargas/documentos.",
          {"asignatura": A, "lugar": S("Carpeta del sistema", enum=["escritorio", "descargas", "documentos", "capturas", "imagenes"])}),
        f("buscar_y_abrir_archivo", "Busca un archivo por su nombre o tema y lo abre.",
          {"consulta": S("Palabras del nombre del archivo"), "lugar": S("Dónde buscar", enum=["uni", "escritorio", "descargas", "documentos"])}, ["consulta"]),
        f("imprimir", "Imprime algo. Siempre pide confirmación al usuario antes de imprimir.",
          {"que": S("Qué imprimir", enum=["tema", "apuntes", "archivo", "lo_ultimo_abierto"]), "asignatura": A, "tema": N("Número de tema"),
           "consulta": S("Nombre del archivo si que=archivo"), "lugar": S("Dónde está el archivo", enum=["uni", "escritorio", "descargas", "documentos"]),
           "doble_cara": B("Imprimir a doble cara")}, ["que"]),
        f("abrir_programa", "Abre cualquier programa, app (también las de la Microsoft Store, como Claude o WhatsApp) o juego instalado, o un "
          "ajuste de Windows (wifi, bluetooth, sonido, impresoras...). Para 'abre X' usa SIEMPRE esto primero, no la web.",
          {"nombre": S("Nombre del programa tal como lo diría el usuario")}, ["nombre"]),
        f("cerrar_programa", "Cierra un programa abierto (como darle a la X). Si no se cierra, ofrece forzarlo.",
          {"nombre": S("Nombre del programa (blitz, epic games, chrome...)"), "forzar": B("true solo si el usuario confirmó forzar el cierre")}, ["nombre"]),
        f("abrir_web", "Abre una página web.", {"url": S("Dirección o web conocida: ubuvirtual, gmail, youtube, calendario...")}, ["url"]),
        f("buscar_internet", "Busca algo en Google o YouTube. Con reproducir=true (YouTube) abre directamente el primer vídeo: úsalo "
          "para 'pon el vídeo de...', 'ponme a X en YouTube', 'abre el último vídeo de...'.",
          {"consulta": S("Qué buscar"), "sitio": S("Dónde", enum=["google", "youtube"]), "reproducir": B("YouTube: abrir el primer vídeo")}, ["consulta"]),
        f("spotify", "Controla Spotify (el usuario tiene Premium). 'me_gusta' guarda la canción que suena en Me gusta; "
          "'anadir_a_playlist' la añade a una lista (la crea si no existe).",
          {"accion": S("Acción", enum=["reproducir", "pausa", "reanudar", "siguiente", "anterior", "volumen", "que_suena", "conectar",
                                        "me_gusta", "anadir_a_playlist"]),
           "tipo": S("Qué reproducir. estilo = género, época, país, ambiente o 'éxitos' (p. ej. 'música española de los 60', "
                     "'tecno', 'reguetón', 'trap urbano', 'éxitos de España ahora', 'para estudiar'); varios_artistas = mezcla de "
                     "artistas; playlist solo si nombra una lista concreta", enum=["cancion", "artista", "varios_artistas", "playlist",
                                                                                  "album", "estilo", "dj", "lo_que_sonaba"]),
           "consulta": S("Título de la canción, artista, lista o disco"), "artista": S("Artista de la canción, si lo dijo"),
           "artistas": {"type": "array", "items": S("Artista"), "description": "Para varios_artistas"},
           "descripcion": S("Para estilo: lo que pidió, completo (género, década, país, ambiente)"), "volumen": N("0-100"),
           "playlist": S("Nombre de la playlist para anadir_a_playlist")}, ["accion"]),
        f("reconocer_cancion", "Escucha 10 segundos por el micrófono y dice qué canción está sonando (como Shazam).", {}),
        f("enviar_whatsapp", "Escribe un WhatsApp. Busca al contacto en la agenda y en WhatsApp, comprueba en pantalla que el chat abierto es "
          "el suyo, lo deja escrito y SOLO se envía si el usuario confirma destinatario y mensaje. Si hay varios parecidos devuelve "
          "estado=elige con los nombres: entonces pregunta cuál y vuelve a llamar con el nombre exacto y exacto=true.",
          {"contacto": S("Nombre del contacto tal como lo dice el usuario (o el nombre exacto elegido)"),
           "mensaje": S("Texto exacto del mensaje, bien redactado"), "exacto": B("true si el contacto es el nombre exacto elegido por el usuario")},
          ["contacto", "mensaje"]),
        f("enviar_email", "Prepara un correo en Gmail. Se deja escrito y SOLO se envía si el usuario confirma.",
          {"destinatario": S("Correo o nombre del contacto"), "asunto": S("Asunto"), "cuerpo": S("Texto del correo, bien redactado y firmado como Benjamin")},
          ["destinatario", "cuerpo"]),
        f("guardar_contacto", "Guarda o actualiza el teléfono y/o correo de un contacto en la agenda de Wiko.",
          {"nombre": S("Nombre"), "telefono": S("Teléfono"), "email": S("Correo electrónico")}, ["nombre"]),
        f("crear_evento", "Crea un evento en Google Calendar (se abre rellenado; el usuario pulsa Guardar).",
          {"titulo": S("Título"), "fecha": S("YYYY-MM-DD"), "hora": S("HH:MM 24 h"), "duracion_min": N("Duración en minutos"),
           "detalles": S("Detalles")}, ["titulo", "fecha"]),
        f("escribir_texto", "Escribe (dicta) un texto en la ventana donde el usuario está escribiendo ahora mismo.",
          {"texto": S("Texto a escribir")}, ["texto"]),
        f("estudiar", "Lee el PDF de un tema o de los apuntes (o el último archivo abierto) y responde: explicar, resumir, "
          "hacer preguntas tipo examen, esquemas, dudas concretas...",
          {"que": S("Qué documento", enum=["tema", "apuntes", "ultimo_archivo"]), "asignatura": A, "tema": N("Número de tema"),
           "peticion": S("Lo que quiere: 'explícame lo más importante', 'hazme 5 preguntas tipo test'...")}, ["que", "peticion"]),
        f("buscar_respuesta", "Busca en Google información actual y responde (noticias, resultados, horarios, precios, "
          "datos que cambian o que no sabes).", {"pregunta": S("Pregunta")}, ["pregunta"]),
        f("temporizador", "Pone un temporizador.", {"minutos": N("Duración en minutos (admite decimales)"), "etiqueta": S("Para qué es")}, ["minutos"]),
        f("cancelar", "Cancela temporizadores, recordatorios o el modo estudio.", {"que": S("Qué cancelar", enum=["temporizador", "recordatorio", "modo_estudio"])}, ["que"]),
        f("recordatorio", "Programa un recordatorio hablado.",
          {"texto": S("Qué recordar"), "en_minutos": N("Dentro de cuántos minutos"), "hora": S("Hora HH:MM en 24 h"), "dia": S("Día", enum=["hoy", "mañana"])}, ["texto"]),
        f("novedades_universidad", "Mira ahora si han subido algo nuevo a UBUVirtual desde la última vez (notas, materiales, anuncios). "
          "Wiko ya lo revisa solo cada 30 minutos y avisa.", {}),
        f("avisos_universidad", "Avisos de entregas de UBUVirtual. sincronizar = programa ya los avisos de Wiko (víspera a las 20:00 y 3 h "
          "antes; se hace solo cada 6 h); calendario = crea un archivo con todas las entregas (con avisos) para meterlas en Google "
          "Calendar y abre la página de importar; proximas = qué entregas hay en el próximo mes.",
          {"accion": S("Acción", enum=["sincronizar", "calendario", "proximas"])}, ["accion"]),
        f("recordatorios", "Ver, borrar o cambiar de hora los recordatorios que ya hay programados (los de Wiko).",
          {"accion": S("Acción", enum=["listar", "borrar", "cambiar_hora"]), "cual": S("Parte del texto del recordatorio, o 'todos'"),
           "hora": S("Nueva hora HH:MM"), "dia": S("Nuevo día", enum=["hoy", "mañana"])}, ["accion"]),
        f("modo_estudio", "Activa o desactiva el modo estudio (pomodoro con avisos).", {"activar": B("true activa, false desactiva"), "minutos": N("Minutos por bloque")}, ["activar"]),
        f("notas_rapidas", "Apunta, lee o abre las notas rápidas del usuario.", {"accion": S("Acción", enum=["apuntar", "leer", "abrir"]), "texto": S("Texto a apuntar")}, ["accion"]),
        f("universidad", "UBUVirtual de Benjamin (todas sus asignaturas del curso, también las del 2º cuatrimestre). "
          "pendientes = entregas y fechas próximas (lo dice en voz); notas_resumen = nota global de cada asignatura; "
          "calificaciones = todas las notas de una asignatura con su estructura y pesos (datos para razonar); "
          "guia_docente = criterios de evaluación oficiales (pesos, mínimos, recuperación) y, con 'pregunta', lo que diga la guía "
          "(temario, profesor, bibliografía, fechas...); notas_en_archivos = notas que los profesores publican en PDF/Excel/avisos "
          "(lee solo las de Benjamin) más los pesos y escalas que indican; materiales = lo que hay subido en la asignatura.",
          {"consulta": S("Qué consultar", enum=["pendientes", "notas_resumen", "calificaciones", "notas_en_archivos", "guia_docente", "materiales"]),
           "asignatura": S("Asignatura tal como la diga el usuario (bases, bioestadística, EDA, redes...)"),
           "pregunta": S("Para guia_docente: la pregunta concreta sobre la guía")}, ["consulta"]),
        f("calcular_nota", "Calcula de forma EXACTA la nota de una asignatura: media ponderada, máximo posible, media necesaria en lo "
          "pendiente para llegar al objetivo y mínimos no cumplidos. Úsalo siempre para cuentas de notas (nunca calcules de cabeza).",
          {"componentes": {"type": "array", "description": "Partes de la evaluación según la guía docente", "items": {"type": "object", "properties": {
              "nombre": S("Parte (teoría, prácticas...)"), "peso": N("Porcentaje 0-100 según la guía"),
              "nota": N("Nota sobre 10 ya conseguida; omítela si aún no la tiene"), "minimo": N("Nota mínima exigida sobre 10 (0 si no hay)")},
              "required": ["nombre", "peso"]}},
           "objetivo": N("Nota final que quiere alcanzar (5 para aprobar por defecto)")}, ["componentes"]),
        f("tiempo_meteorologico", "Dice el tiempo en Burgos.", {"dia": S("Día", enum=["hoy", "mañana"])}),
        f("sistema", "Acciones del ordenador. captura_pantalla admite nombre y carpeta para guardarla ya con ese nombre y en esa carpeta.",
          {"accion": S("Acción", enum=[
            "subir_volumen", "bajar_volumen", "silenciar", "captura_pantalla", "ver_ultima_captura", "bateria", "bloquear", "apagar",
            "reiniciar", "suspender", "cancelar_apagado"]),
           "nombre": S("Nombre para la captura (opcional, sin extensión)"),
           "carpeta": S("Carpeta donde guardarla (opcional): 'escritorio', 'escritorio/Prácticas', 'uni/Bases de datos'... se crea si no existe")},
          ["accion"]),
        f("mirar_pantalla", "Mira lo que hay ahora en la pantalla del usuario y responde a una pregunta sobre ello (qué es esto, cómo hago esto aquí, qué pone...).",
          {"pregunta": S("Lo que quiere saber")}, ["pregunta"]),
        f("controlar_ordenador", "Toma el control del ratón y el teclado para hacer una tarea en el ordenador, mirando la pantalla paso a paso. "
          "Úsalo cuando el usuario pida que lo hagas tú o acepte que lo hagas. No para pagar, contraseñas ni borrar cosas.",
          {"tarea": S("La tarea concreta a completar, con todo el detalle")}, ["tarea"]),
        f("ejecutar_comando", "Ejecuta un comando de PowerShell en el ordenador del usuario (para ajustes o información del sistema que no tengan otra herramienta). "
          "El usuario lo confirmará antes. Nunca borres archivos ni cambies seguridad.",
          {"comando": S("Comando de PowerShell"), "explicacion": S("Qué hace, en una frase sencilla")}, ["comando", "explicacion"]),
        f("ensenar_orden", "Guarda una orden personalizada: cuando el usuario diga 'frase', hacer esas órdenes.",
          {"frase": S("La frase que dirá"), "ordenes": {"type": "array", "items": {"type": "string"}, "description": "Órdenes en lenguaje natural"}}, ["frase", "ordenes"]),
        f("ajustes_asistente", "Cambia cómo se comporta Wiko.",
          {"ajuste": S("Ajuste", enum=["siguiente_voz", "voz_gemini", "voz_normal", "hablar_mas", "hablar_menos", "pausar_escucha"])}, ["ajuste"]),
        # --- control de Windows
        f("ventanas", "Gestiona ventanas abiertas: listar qué hay abierto, cambiar a una, minimizar, maximizar, restaurar, cerrar, o minimizar todo (ver escritorio).",
          {"accion": S("Acción", enum=["listar", "enfocar", "minimizar", "maximizar", "restaurar", "cerrar", "minimizar_todo"]),
           "ventana": S("Programa o parte del título de la ventana")}, ["accion"]),
        f("procesos", "Consulta qué programas consumen más memoria o CPU, o fuerza el cierre de un programa colgado (pide confirmación).",
          {"accion": S("Acción", enum=["consultar", "forzar_cierre"]), "orden": S("Ordenar por", enum=["memoria", "cpu"]),
           "nombre": S("Programa a cerrar")}, ["accion"]),
        f("archivos", "Gestiona archivos y carpetas del usuario. Rutas tipo 'escritorio/carpeta/archivo.pdf', 'descargas/...', "
          "'documentos/...', 'imagenes/...', 'capturas/...', 'uni/<asignatura>/...' o rutas completas. Para el archivo recién creado, "
          "abierto o mencionado ('la', 'eso', 'la captura') pon ruta='ultimo'. Si no sabes la carpeta, pon solo el nombre: se busca solo. "
          "Si el destino de mover/copiar no existe se crea. deshacer = revierte el último renombrado o movimiento. "
          "Eliminar pide confirmación y va a la Papelera.",
          {"accion": S("Acción. ordenar = ordena una carpeta (p. ej. 'descargas') en subcarpetas por tipo, con confirmación; "
                       "deshacer_orden = la deja como estaba", enum=["listar", "crear_carpeta", "crear_archivo", "copiar", "mover",
                                                                     "renombrar", "eliminar", "abrir", "ordenar", "deshacer_orden",
                                                                     "deshacer"]),
           "ruta": S("Archivo o carpeta ('ultimo' = el último archivo)"), "destino": S("Carpeta destino (copiar/mover)"), "nuevo_nombre": S("Nombre nuevo (renombrar)"),
           "contenido": S("Texto del archivo nuevo (crear_archivo)")}, ["accion"]),
        f("pulsar_teclas", "Pulsa una combinación de teclas en la ventana activa, p. ej. 'ctrl+s', 'alt+tab', 'win+e', 'ctrl+shift+t', 'f5'.",
          {"teclas": S("Combinación con +")}, ["teclas"]),
        f("poner_volumen", "Pone el volumen del ordenador en un nivel exacto.", {"nivel": N("0-100")}, ["nivel"]),
        # --- memoria a largo plazo
        f("recordar", "Guarda un recuerdo duradero: una preferencia, un proyecto, una tarea pendiente, una decisión, un dato de una persona... "
          "Úsalo cuando te lo pida ('acuérdate de...') o cuando diga algo claramente importante para el futuro.",
          {"texto": S("Lo que hay que recordar, en una frase clara en tercera persona"),
           "categoria": S("Tipo", enum=["preferencia", "proyecto", "tarea", "decision", "persona", "dato"])}, ["texto", "categoria"]),
        f("consultar_memoria", "Busca en tus recuerdos guardados (los que no aparecen ya en el contexto) o lista los de un tipo.",
          {"busqueda": S("Palabras clave"), "categoria": S("Tipo", enum=["preferencia", "proyecto", "tarea", "decision", "persona", "dato"])}),
        f("editar_recuerdo", "Corrige un recuerdo o marca una tarea como hecha.",
          {"id": N("Número del recuerdo"), "texto": S("Texto nuevo"), "hecho": B("true si la tarea está hecha")}, ["id"]),
        f("olvidar", "Borra un recuerdo (pide confirmación).", {"id": N("Número del recuerdo")}, ["id"]),
        f("buscar_conversaciones", "Busca lo que el usuario te dijo en conversaciones pasadas ('¿qué te dije del...?').",
          {"busqueda": S("Palabras clave")}, ["busqueda"]),
        # --- modos, tareas autónomas, vigilancia, notificaciones, rendimiento, voz
        f("cambiar_modo", "Cambia el modo de funcionamiento de Wiko.",
          {"modo": S("Modo", enum=["normal", "desarrollador", "investigador", "gaming", "autonomo", "seguridad", "administrador"])}, ["modo"]),
        f("tarea_autonoma", "Lanza una tarea larga en segundo plano que se planifica, ejecuta y verifica sola (se puede pausar o cancelar). "
          "tipo=investigacion: busca en varias fuentes, las contrasta y guarda un informe en Documentos. tipo=general: tareas de varios "
          "pasos en el ordenador.", {"objetivo": S("El objetivo completo y detallado"), "tipo": S("Tipo", enum=["investigacion", "general"])},
          ["objetivo", "tipo"]),
        f("gestionar_tareas", "Consulta, pausa, reanuda o cancela las tareas autónomas.",
          {"accion": S("Acción", enum=["listar", "pausar", "reanudar", "cancelar", "cancelar_todas"]), "id": N("Número de tarea")}, ["accion"]),
        f("supervision", "Activa o desactiva la supervisión de pantalla (revisa cada cierto tiempo y avisa de errores).",
          {"activar": B("true activa, false desactiva"), "intervalo_s": N("Segundos entre revisiones (mín. 10)")}, ["activar"]),
        f("notificaciones", "Ajusta las notificaciones: no molestar, activarlas o desactivarlas, o una categoría.",
          {"accion": S("Acción", enum=["no_molestar_on", "no_molestar_off", "activar", "desactivar", "activar_categoria", "desactivar_categoria", "ultimas"]),
           "categoria": S("Categoría", enum=["tareas", "errores", "avisos", "recordatorios", "eventos", "seguridad", "procesos"])}, ["accion"]),
        f("rendimiento", "Dice cuánto consume Wiko (medido de verdad) y el estado del sistema: CPU, RAM, gráfica, batería, módulos.", {}),
        f("modulo", "Activa o desactiva un módulo de Wiko.",
          {"modulo": S("Módulo", enum=["escucha", "whisper", "voz", "cerebro_local", "control", "vision", "supervision", "tareas", "memoria",
                                      "comunicacion", "spotify", "integraciones", "notificaciones", "pausa_juegos", "seguridad",
                                      "agentes", "iniciativa", "portapapeles", "buscador", "habilidades", "automatizaciones"]),
           "activar": B("true activa")}, ["modulo", "activar"]),
        f("voz", "Ajusta la voz de Wiko. Niveles: silencioso (solo texto), discreto (voz solo para lo importante), normal.",
          {"accion": S("Acción", enum=["silenciar", "reactivar", "volumen", "velocidad", "emocional_on", "emocional_off",
                                      "nivel_silencioso", "nivel_discreto", "nivel_normal"]),
                                             "valor": N("Volumen 0-100 o velocidad -50..50 (%)")}, ["accion"]),
        f("parada_emergencia", "Para TODO al instante (voz, control del ordenador, tareas, supervisión). Úsalo si el usuario pide parar todo.", {}),
        # --- integraciones
        f("github", "Consulta GitHub del usuario: repos, notificaciones, incidencias abiertas, últimos commits; o crea una incidencia (pide confirmación).",
          {"accion": S("Acción", enum=["repos", "notificaciones", "incidencias", "ultimos_commits", "crear_incidencia"]),
           "repo": S("propietario/repositorio"), "titulo": S("Título de la incidencia"), "cuerpo": S("Descripción")}, ["accion"]),
        f("home_assistant", "Casa domótica (Home Assistant): ver estados o encender/apagar luces, enchufes, escenas... (no cerraduras ni alarmas).",
          {"accion": S("Acción", enum=["estados", "encender", "apagar", "alternar", "activar_escena"]), "entidad": S("entity_id, p. ej. light.salon"),
           "buscar": S("Texto para buscar dispositivos")}, ["accion"]),
        f("discord", "Abre Discord o publica un mensaje en el canal conectado por webhook (pide confirmación antes de publicar).",
          {"accion": S("Acción", enum=["abrir", "publicar"]), "mensaje": S("Mensaje")}, ["accion"]),
        # --- buscador, lectura de archivos, portapapeles
        f("buscar_archivos", "Buscador universal del PC (escritorio, documentos, descargas, uni): por nombre y CONTENIDO, con filtros de "
          "tipo y fecha. Convierte la petición en palabras clave (sin 'busca', 'documento', 'que contenga'...). También lista proyectos.",
          {"palabras": S("Palabras clave del nombre o del contenido"), "tipos": {"type": "array", "items": S("Tipo", enum=[
              "pdf", "word", "excel", "presentacion", "imagen", "video", "audio", "codigo", "texto", "comprimido"])},
           "desde_dias": N("Modificado hace como mucho N días (p. ej. 'del mes pasado' = 60)"), "hasta_dias": N("Modificado hace al menos N días"),
           "solo_nombre": B("true para buscar solo en el nombre"), "carpeta": S("Parte de la ruta, p. ej. Descargas, BD"),
           "orden": S("Orden", enum=["relevancia", "recientes"]), "proyectos_de": S("Para listar proyectos: java, python, r, web, sql, c o todos")}),
        f("leer_archivo", "Lee un archivo del PC (PDF, Word, Excel, CSV, código, imagen) y responde una pregunta sobre su contenido.",
          {"ruta": S("Ruta completa o tipo escritorio/archivo.pdf"), "pregunta": S("Qué quiere saber o hacer con él")}, ["ruta", "pregunta"]),
        f("portapapeles", "Historial de lo que el usuario ha copiado: buscar, recuperar (lo vuelve a poner en el portapapeles), último código/enlace, "
          "resumir lo copiado, organizar por categorías, favoritos y borrar.",
          {"accion": S("Acción", enum=["buscar", "recuperar", "resumir_actual", "organizar", "favorito", "borrar_todo"]),
           "texto": S("Palabras a buscar"), "categoria": S("Categoría", enum=["enlace", "código", "texto", "correo", "teléfono", "ruta", "número"]),
           "desde_horas": N("Copiado en las últimas N horas (ayer = 48)"), "id": N("Id del elemento"), "pegar": B("true para pegarlo también")}, ["accion"]),
        # --- equipo de agentes
        f("equipo_agentes", "Delega en tu equipo de especialistas (corre en segundo plano): programador (código y errores), investigador "
          "(información y fuentes), analista (documentos, datos, tablas), tecnico (problemas del PC), asistente (organización y planificación). "
          "Usa UN agente si basta; varios solo si la tarea lo necesita. No lo uses para cosas que resuelves tú con una herramienta.",
          {"objetivo": S("Encargo completo y concreto"), "agentes": {"type": "array", "items": S("Agente", enum=["programador", "investigador",
           "analista", "tecnico", "asistente"])}, "modo": S("Cómo colaboran", enum=["cadena", "paralelo"])}, ["objetivo", "agentes"]),
        # --- habilidades
        f("crear_habilidad", "Aprende una habilidad nueva ('aprende a organizar mis descargas'): la diseña con tus herramientas, la prueba en seco, "
          "se la enseña al usuario y la guarda si la aprueba.", {"descripcion": S("Qué debe saber hacer, con todo el detalle que dio")}, ["descripcion"]),
        f("usar_habilidad", "Ejecuta una habilidad aprendida.", {"nombre": S("Nombre de la habilidad"),
          "valores_json": S("Valores de sus parámetros en JSON, si tiene")}, ["nombre"]),
        f("gestionar_habilidades", "Lista, activa, desactiva, duplica o elimina habilidades (eliminar pide confirmación).",
          {"accion": S("Acción", enum=["listar", "activar", "desactivar", "duplicar", "eliminar", "ver"]), "nombre": S("Habilidad")}, ["accion"]),
        # --- automatizaciones
        f("crear_automatizacion", "Programa algo para que se haga solo: a una hora (y días), en una fecha, cada X minutos, al iniciar, cuando se "
          "abra o cierre un programa, cuando termine una descarga, cuando aparezca un archivo, al terminar una tarea, al cambiar de modo o "
          "de batería. La acción es una orden en lenguaje natural o una habilidad.",
          {"nombre": S("Nombre corto"), "disparador": S("Cuándo", enum=["hora", "fecha", "intervalo", "inicio", "app_abierta", "app_cerrada",
           "descarga_terminada", "archivo_nuevo", "tarea_terminada", "modo", "bateria"]),
           "valor": S("HH:MM para hora; AAAA-MM-DD HH:MM para fecha; programa para app_*; carpeta para archivo_nuevo; modo; enchufado/bateria"),
           "dias": {"type": "array", "items": S("Día", enum=["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"])},
           "cada_min": N("Para intervalo (mínimo 15)"), "orden": S("Qué hacer, como si lo dijera el usuario"), "habilidad": S("O la habilidad a usar"),
           "esencial": B("true si debe hacerse también en modo gaming")}, ["nombre", "disparador"]),
        f("gestionar_automatizaciones", "Lista, pausa, reanuda, ejecuta ya, elimina (pide confirmación) o muestra el historial de las automatizaciones.",
          {"accion": S("Acción", enum=["listar", "pausar", "reanudar", "ejecutar", "eliminar", "historial"]), "nombre": S("Automatización")}, ["accion"]),
        f("iniciativa", "Consulta el diagnóstico del centro de iniciativa o ajusta su nivel: 0 apagado, 1 solo problemas importantes, 2 sugerencias proactivas (predeterminado), 3 prepara acciones para aprobación. Devuelve si el módulo y sus eventos/monitor están conectados, actividad recibida y errores.",
          {"nivel": N("0 a 3"), "reiniciar_aprendizaje": B("true para olvidar qué sugerencias rechazó")}),
        f("apuntar_deseo", "Apunta algo que el usuario pidió y que todavía no sabes hacer, para aprenderlo más adelante.", {"peticion": S("Lo que pidió")}, ["peticion"]),
    ]


# Para gastar menos cupo y responder antes, a la IA solo se le mandan las herramientas que pueden hacer falta.
HERR_SIEMPRE = {"abrir_programa", "cerrar_programa", "abrir_web", "buscar_internet", "spotify", "buscar_respuesta", "recordatorio",
                "temporizador", "sistema", "mirar_pantalla", "controlar_ordenador", "poner_volumen", "ventanas", "recordar",
                "consultar_memoria", "abrir_tema", "universidad", "tiempo_meteorologico", "apuntar_deseo", "cancelar", "recordatorios"}
HERR_GRUPOS = [
    (r"tema|apunte|asignatura|ubu|nota|examen|entrega|guia|estudi|bases|genetica|bioestad|estructura|fisio|tarea|pendiente|aprob|"
     r"curso|profe|materia|pomodoro|test|pregunta|seminario|practica|subido|calificaci|convocatoria|parcial",
     {"abrir_apuntes", "estudiar", "calcular_nota", "novedades_universidad", "avisos_universidad", "modo_estudio", "imprimir",
      "buscar_y_abrir_archivo", "notas_rapidas"}),
    (r"archivo|carpeta|documento|pdf|word|excel|descarga|escritorio|mueve|mover|copia|renombra|borra|papelera|imprim|\blee\b|"
     r"leer|resum|busca|donde (esta|tengo)|abre|abrir|pon(me)? el",
     {"abrir_carpeta", "buscar_y_abrir_archivo", "imprimir", "archivos", "buscar_archivos", "leer_archivo", "abrir_apuntes"}),
    (r"whatsapp|mensaje|manda|envia|escribe|escribir|correo|email|gmail|contacto|agenda|evento|calendario|dicta|telefono|numero",
     {"enviar_whatsapp", "enviar_email", "guardar_contacto", "crear_evento", "escribir_texto"}),
    (r"cancion|musica|shazam|suena|spotify|playlist|lista|disco|album|dj",
     {"reconocer_cancion"}),
    (r"apunta|nota rapida|mis notas", {"notas_rapidas"}),
    (r"proceso|\bram\b|cpu|rendimiento|consum|lento|tecla|pulsa|atajo|comando|powershell|windows|instal|driver|temperatura|"
     r"bateria|teclado|raton|pantalla|grafica|disco duro|espacio",
     {"procesos", "rendimiento", "pulsar_teclas", "ejecutar_comando"}),
    (r"recuerda|recuerdas|olvida|memoria|te dije|dijimos|conversacion|ayer|antes|la otra vez|sabes de mi",
     {"editar_recuerdo", "olvidar", "buscar_conversaciones"}),
    (r"modo|voz|habla|calla|notificaci|modulo|activa|desactiva|apaga|enciende|iniciativa|supervis|emergencia|ajuste|configur|"
     r"ensena|cuando diga|silencio|discreto",
     {"cambiar_modo", "ajustes_asistente", "voz", "notificaciones", "modulo", "iniciativa", "supervision", "parada_emergencia",
      "ensenar_orden"}),
    (r"tarea|investiga|informe|agente|equipo|habilidad|automati|cada (dia|lunes|martes|miercoles|jueves|viernes|semana|hora|manana)|"
     r"todos los|portapapeles|copie|copiado|github|commit|repositorio|discord|home assistant|luz|luces|enchufe|segundo plano",
     {"tarea_autonoma", "gestionar_tareas", "equipo_agentes", "crear_habilidad", "usar_habilidad", "gestionar_habilidades",
      "crear_automatizacion", "gestionar_automatizaciones", "portapapeles", "github", "home_assistant", "discord"}),
]
