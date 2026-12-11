# Informe de validación · Producción v1.0

Fecha: 9 de diciembre de 2026 (Europe/Madrid). Base exacta: `Inmobiliaria_Nube_V3_Avance_20261209`. Se conservaron los archivos funcionales de esa base, excluyendo cachés/dependencias instaladas; el manifiesto registra los modificados y los nuevos. No se ha operado sobre la instalación de la empresa.

## Resultados ejecutados

| Verificación | Resultado real | Alcance |
|---|---|---|
| Python, batería principal | **468 pruebas correctas**, 51 subcasos correctos, **8 omitidas** | Personal, comercial, seguridad, migraciones y herramientas de regresión; `tests/` |
| Interfaz JS | **23 correctas** | DOM del panel y calendario/Personal/V3 |
| Motor JS | **77 correctas** | Motor heredado, mapeos, protecciones, campañas y JSON-2 con respuestas controladas |
| Ampliación interfaz Personal | **2 correctas** | Vista previa/declaración y administración agrupada |
| PostgreSQL real aislado | Correcto en las pruebas que lo requieren | Servidor/cliente **16.2** temporal en loopback, restauración y roles; no una base real de la empresa |
| Arranque web de producción | Correcto | Factory Flask real con PostgreSQL, login, MFA y acceso privado; no contenedor Railway |
| Sintaxis/importación Python | Correcto | compileall; comprobación F821/F822/F823 de Ruff |
| Análisis de dependencias Python | 30 paquetes, **0 vulnerabilidades conocidas** en el resultado | pip-audit del lock cloud; no sustituye monitorización futura |
| Dependencias npm | **0 avisos** en npm audit | Incluye informe JSON |
| YAML Compose conservado | 17 archivos parseados sintácticamente | Reconocidos tags !override; no validación Docker Compose ni arranque |
| Integridad de entrega | Huellas SHA-256, verificación y comprobación de contenido del ZIP | Código, configuración de ejemplo, pruebas y documentación; sin dependencias instaladas ni datos de producción |

Los 102 casos JS corresponden a tres ejecuciones indicadas en la tabla. No se contabiliza dos veces la prueba managed_tags que ya está incluida en el motor.

Las ocho omisiones Python son: cuatro variantes de configuración Compose sin CLI/daemon; tres comprobaciones de Docker/Windows que necesitan ese entorno; una comprobación del empaquetado **histórico de fase 6**, que no corresponde al manifiesto de esta entrega completa Railway. La integridad actual se comprueba por `ops.release` y la comprobación del ZIP. Ninguna omisión se declara superada.

Los registros finales y los informes de dependencias/análisis se incluyen en `validation/`. Solo contienen ejecución sintética, no secretos ni registros laborales/clientes reales. Pruebas que aparezcan como “live” en nombres históricos utilizan adaptadores simulados; no se han enviado comunicaciones reales.

## Conservación, migración y recuperación probadas

- Esquema anterior representativo, usuario y verificador de contraseña conservados, ocho empresas, campaña histórica y registro laboral sintético.
- Migración aditiva aplicada **dos veces**, conservación de filas/relaciones relevantes, marcador de versión sin duplicar y permisos mínimos PostgreSQL.
- Denegación del acceso a secretos MFA al rol del trabajador; verificación TOTP sobre el rol real de Personal.
- Copia consistente de las dos bases, pg_dump, restauración aislada, comparación de huellas, cifrado/descifrado y rechazo de copia alterada.
- Restauración solo sobre destinos vacíos; rechazo de sobrescritura de una base con registros nuevos.
- Formato de exportación anterior, importación de esquema/datos sintéticos en bases nuevas y verificación de registros originales.
- Recuperación de archivos auxiliares mediante semillas cifradas, ejecución repetida sin pisar contenido nuevo, separación de claves privadas y conservación de la configuración original.
- Asistente de variables repetido, conservación de credenciales/valores previos y prioridad de la clave original de bóveda sobre la temporal del primer montaje.

Esto demuestra el procedimiento representativo; **no afirma que tu migración Windows→Railway real se haya completado**. No había acceso al PostgreSQL/volúmenes reales, Docker Desktop, cuenta Railway ni credenciales de los proveedores.

## MFA y controles probados

TOTP con vector RFC 6238, semillas cifradas, caducidad, bloqueo persistente por intentos, antirreutilización, cambio de contraseña/alcance, separación de audiencia y códigos de recuperación de un uso. Tras el primer factor no hay sesión de aplicación. Se probó tanto la integración comercial como Personal; un administrador técnico sin ID laboral puede gestionar por el servicio privado, pero no entrar como empleado ficticio.

El perímetro se probó en aplicación con solicitudes controladas: cerrado sin confirmación, IP ajena rechazada, Host HTTPS validado y X-Forwarded-For ignorado como autoridad. **No equivale a haber probado el borde de Railway ni sus certificados**; son criterios obligatorios del manual de aceptación.

## Clasificación funcional

| Funcionalidad | Clasificación | Límite |
|---|---|---|
| Persistencia/roles, migración, respaldo/restauración de bases | Probadas y operativas en entorno aislado | PostgreSQL 16.2; confirmar imagen/cliente 17 del despliegue |
| Contraseñas, MFA, audiencias y permisos del backend | Probadas y operativas en entorno aislado | Alta en autenticador y acceso HTTPS real pendientes |
| Fichajes/pausas, correcciones, aprobaciones, calendario laboral, cálculos, PDF/Excel, incidencias | Lógica probada y operativa en entorno aislado | Horarios, saldos y acciones reales de Odoo necesitan aceptación |
| Importación/sincronización/ausencias Odoo | Probadas con respuestas de Odoo simuladas; persistencia real aislada | Credencial/esquema/permiso y conciliación real pendientes |
| Conversaciones simultáneas, memoria, filtros de datos, duplicados y colas | Probadas en entorno aislado | Prueba de chats reales/proveedor pendiente |
| Telegram, correo/portales, Asana | Adaptadores probados con respuestas controladas | Estado real de conexiones conservadas no verificable desde aquí |
| Gemini | Implementado con límites y validación de adaptador en simulación | API/modelo/tarifas/consumo real pendientes de configuración/autorización |
| Gmail API | Implementado y probado en simulación | OAuth, ámbitos, token y buzón real pendientes |
| WhatsApp | Preparado/simulado; bloqueado por servicio externo pendiente | Meta, número, plantillas/coexistencia y autorización pendientes |
| Campañas, CSV, aprobaciones, consentimiento, seguimiento y deduplicación | Probadas en entorno aislado/simulación de proveedores | Envío/seguimiento real se autoriza por separado |
| Captación, Excel, cálculos de inversión y perímetros | Cálculos/importaciones probados con datos sintéticos | Fuentes, Odoo Documentos, Asana y Catastro reales pendientes |
| Docker/Railway, reinicio de contenedor, límites y TLS de borde | Implementados, pendientes de validación real | No se construyó ni desplegó la imagen aquí |
| Restricción IP en borde Railway | Pendiente de configuración y verificación real | Mantener panel cerrado hasta comprobarla |
| Pasarela de publicación/inbox completo de portales | No completada/verificada como integración comercial real | Depende de contrato, especificación y acceso autorizado |
| Herramientas secundarias heredadas con llamada directa a proveedores desde HTTP | No completadas en el panel separado Railway | Ver LIMITACIONES_PENDIENTES.md; código local conservado, no abrir secretos al HTTP para habilitarlas |

## Revisión estática de seguridad

Bandit: **0 avisos altos, 40 medios y 63 bajos**. No se presenta como un escaneo sin hallazgos.

- 36 medios B608 corresponden a composición SQL sobre tablas/columnas internas, catálogos o listas permitidas; los valores usan parámetros y los identificadores de mantenimiento se citan mediante psycopg.sql. Se mantienen los hallazgos visibles para mantenimiento/revisión.
- Dos B104 son listeners de salud en interfaces del contenedor: no tienen dominio público ni exponen comandos/archivos. No confundir bind interno con autorización de publicación.
- B314 es el lector XML de un XLSX generado internamente por el propio exportador de informes. El XML externo catastral se cambió a defusedxml y rechaza DTD.
- B323 es el diagnóstico heredado de **localhost** para reconocer un certificado local autofirmado; lee exclusivamente /health, sin enviar credenciales. Railway no utiliza ese modo de TLS ni lo exige para integraciones.

No se han suprimido globalmente hallazgos ni desactivado MFA/controles para arrancar. Esta revisión no equivale a certificación de seguridad independiente ni a una prueba de penetración del despliegue real.

## Reproducir

```text
python -m pip install -r requirements.dev.txt
python -m pytest -q -rs tests
npm ci
npm run test:ui
npm run test:engine
node --test tests/cloud_employee_ui.test.mjs
python -m ops.release .
```

Para ejecutar los casos PostgreSQL hay que proporcionar **TEST_POSTGRES_BIN** con initdb, pg_ctl, psql, pg_dump, pg_restore y createdb de un servidor temporal. En esta elaboración se usó PostgreSQL 16.2 en loopback, sin proveedor externo. Sin esa variable los casos deben constar omitidos, no superados. Docker/PowerShell/Railway se prueban según el manual específico y no mediante estos mocks.

## Dictamen de entrega

Código y procedimiento preparados para **primer despliegue y aceptación controlados en la infraestructura definitiva**, con comunicaciones/escrituras externas apagadas. La aptitud para uso diario se decide después de build, seguridad de borde, migración de datos reales y aceptación por módulo en Railway. No se declara producción real completada ni se solicitan servicios de pago desde esta entrega.
