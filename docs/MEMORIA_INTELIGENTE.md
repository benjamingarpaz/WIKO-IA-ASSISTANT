# Memoria inteligente avanzada

La memoria avanzada se añade como capa local independiente; no reemplaza `memoria.py` ni `recuerdos.json`.

## Componentes
- `memoria_inteligente.py`: SQLite con WAL y cinco tipos: personal, episódica, semántica, proyectos y procedimental.
- Cada recuerdo conserva etiquetas, importancia, confianza, origen, frecuencia, accesos, fecha de actualización y caducidad opcional.
- Búsqueda híbrida: FTS5 cuando SQLite lo soporta y puntuación léxica de respaldo, ponderada por cobertura, recencia, importancia y proyecto.
- Recuperación contextual: añade como máximo seis recuerdos y 1.800 caracteres al contexto de IA.
- Compatibilidad: sincroniza los recuerdos JSON relevantes cuando se consulta un tema.
- Captura episódica local: registra intercambios no triviales al terminar respuestas normales, con límites y filtro de credenciales.
- Consolidación: archiva recuerdos caducados y fusiona duplicados exactos sin eliminar información.
- Gestión programática: guardar, buscar, editar, borrar, estadísticas y consolidar.

## Privacidad y configuración
La base `memoria_inteligente.sqlite3` se crea localmente y está excluida de Git. La captura automática se puede desactivar en `config.json` con `"memoria_inteligente_auto": false`. No se generan embeddings remotos ni se envían recuerdos a terceros para indexarlos. El subconjunto recuperado sí se incorpora a la petición del modelo activo para responder.

El filtro evita guardar textos que parecen contener claves API, contraseñas, tokens o claves privadas, pero no es infalible. No guardes deliberadamente secretos en la memoria.

## Pruebas
Ejecuta `python pruebas_memoria_inteligente.py` para las pruebas aisladas. Después ejecuta la suite completa con `python pruebas.py`. Las pruebas deben ejecutarse en Windows dentro del entorno virtual del proyecto.
