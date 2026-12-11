# Inmobiliaria Nube V3 · Producción v1.0

Entrega completa sobre `Inmobiliaria_Nube_V3_Avance_20261209`. Fecha: 9 de diciembre de 2026. Aplicación independiente de Jarvis.

**Empieza por `DESPLEGAR_EN_RAILWAY.md`.** No copies esta carpeta encima de tu instalación Windows. Extrae el ZIP aparte y conserva la instalación y sus volúmenes como origen de migración.

La distribución contiene el código, imagen de producción, catálogo de servicios, asistente de variables, importación de la instalación existente, migraciones, respaldo/restauración y pruebas. Arranca con operaciones externas desactivadas. El portal Personal utiliza PostgreSQL incluso en este modo: cualquier fichaje que registres queda guardado; las jornadas ficticias se prueban exclusivamente en un entorno aislado.

## Documentos

- `DESPLEGAR_EN_RAILWAY.md`: pasos desde Railway vacío hasta primera comprobación.
- `CONFIGURAR_CONEXIONES.md`: reutilización de claves y activación progresiva.
- `ACTUALIZACIONES_Y_RECUPERACION.md`: actualizar, respaldar y recuperar sin borrar registros nuevos.
- `MANUAL_PRUEBAS_PRODUCCION.md`: aceptación real y autorización por módulos.
- `INFORME_VALIDACION.md` y `LIMITACIONES_PENDIENTES.md`: resultados ejecutados y límites de la entrega.
- `SEGURIDAD_RAILWAY.md`: MFA, IP, roles, aislamiento y custodia de secretos.
- `CAMBIOS_PRODUCCION.md`: cambios respecto al avance base.
- `RELEASE.json`: versión y huellas SHA-256 de los archivos distribuidos.

Los scripts Compose, Caddy y Windows históricos se conservan para compatibilidad y referencia. **No son el procedimiento para instalar esta edición en Railway.** `LEEME_AVANCE.md`, `CHECKPOINT_SHA256.json` y los informes anteriores describen únicamente la base histórica; prevalece la documentación de esta entrega.

## Estado verificable

No se ha creado ni contratado ningún servicio, desplegado esta versión en tu cuenta, modificado tu instalación ni enviado comunicaciones reales. No se incluyen credenciales reales ni copias de bases de producción. Las pruebas automatizadas no sustituyen la aceptación en Railway, la verificación de sus reglas IP ni las pruebas autorizadas con Odoo y proveedores. Consulta el informe antes de activar escrituras o envíos.
