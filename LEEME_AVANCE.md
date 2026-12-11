# Inmobiliaria Nube V3 — avance acumulado de desarrollo

**NO INSTALAR SOBRE PRODUCCIÓN.** No es la entrega final instalable.

La base original y los 51 archivos del parche fase 6 se han verificado por SHA-256.
El código recuperado conserva las funcionalidades de la base y añade correcciones
progresivas de Personal. La instalación real y sus datos no se han tocado.
No se incluyen secretos ni copias de bases de producción. No se han enviado mensajes
ni modificado Odoo. Jarvis no se ha modificado.

Tras el reinicio del entorno se ha repetido la validación: 446 pruebas Python,
51 subpruebas y 104 pruebas JavaScript superadas. Ocho pruebas quedan omitidas.
Leer `docs/consolidacion/ESTADO.md` y `docs/consolidacion/VALIDACION.md`.

MFA, bajas/traslados, despliegue cloud y actualizador final siguen pendientes.
Los perfiles nuevos están desactivados por defecto y su publicación pública bloqueada.
Los instaladores heredados se conservan solo como código de referencia; no ejecutarlos
para aplicar este avance. No contiene un V3_RELEASE.json instalable.

Verificar integridad: `python release_tools/verificar_avance.py RUTA_DEL_ZIP`.
El código completo del avance queda guardado para continuar sin rehacerlo.
