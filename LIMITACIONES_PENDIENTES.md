# Límites y pendientes de aceptación

Esta entrega es el paquete completo para **primer despliegue controlado en Railway**, no una afirmación de que vuestra producción ya ha sido migrada o certificada.

## Antes de abrir uso diario

1. Ejecutar build de Dockerfile.railway en Railway, comprobar dependencias de imagen, arranque y recursos. No había Docker daemon en el entorno de elaboración: no se afirma haber construido/arrancado esa imagen aquí.
2. Configurar y probar Edge Rules reales en ambos paneles privados, IPv4 autorizada, cabeceras, dominio/HTTPS y MFA desde oficina/fuera. El código falla cerrado hasta confirmar el perímetro; no saltarse el cierre.
3. Exportar el despliegue Windows real, importar en dos destinos vacíos y verificar usuarios, contraseñas, empresas, documentos, históricos y volúmenes. Hay pruebas con esquema anterior y datos sintéticos, no acceso a vuestro estado PostgreSQL real.
4. Ejecutar scripts PowerShell/CLI en el PC real. No se ha ejecutado PowerShell ni Docker Desktop de ese equipo desde aquí. Los archivos son compatibles por diseño y la lógica Python tiene pruebas; esto no acredita su ejecución real.
5. Probar recuperación de snapshots y archivos de Railway además del respaldo cifrado de las bases. Un backup de mantenimiento no incluye por sí solo todos los secretos/volúmenes de los demás servicios. No hay restauración automática encima de datos nuevos.
6. Verificar permisos y esquema real Odoo HR antes de aceptar saldos, ausencias y sincronización. No crear jornadas/ausencias ficticias en vuestra producción. Los adaptadores se prueban con respuestas controladas y PostgreSQL real aislado, no escribiendo en Odoo de la empresa.

## Integraciones externas

- Gemini: adaptador y límites implementados. Faltan clave/modelo/tarifas y aceptación real autorizada. No se ha consumido API de pago ni prometido una factura exacta.
- Odoo, Asana, correo, Telegram: se preservan conectores/configuración recuperable; vigencia real debe volver a verificarse tras migrar. No se han utilizado aquí las credenciales del PC. Un lector Telegram antiguo en otro ordenador no queda excluido mediante un lock local del servidor nuevo: corte coordinado obligatorio.
- Gmail: adaptador OAuth/API nuevo con pruebas simuladas. Requiere autorización Google y prueba de token, ámbito, paginación/volumen y autenticidad de mensajes; no marcar activo por haber rellenado JSON. El formulario simplificado configura SMTP/IMAP; OAuth se configura técnicamente en Railway.
- WhatsApp: pendiente de Meta. Solo API oficial, sin Web. No se garantiza coexistencia app/API, uso de números personales o publicación en cualquier grupo. No se han hecho envíos reales.
- Portales: se procesan notificaciones realmente recibidas, no se acredita lectura exhaustiva de inbox. La pasarela de publicación debe validarse con la especificación/contrato del portal; no hay una API universal que se dé por operativa.
- Captación: fuentes/importaciones autorizadas. No se habilita scraping no autorizado para simular cobertura. Exportaciones Odoo/Asana necesitan permiso de escritura explícito.

## Operación y costes

No hay garantía de disponibilidad 24/7 por software solamente. Configurar alertas, copias, espacio, recursos, acceso técnico y mantenimiento. Railway healthchecks protegen despliegues; no son un monitor externo continuo. Los listeners de workers confirman que el hijo vive, no que todos los proveedores funcionen. El monitor de backups muestra estado de su última copia y puede necesitar alertas adicionales de operación.

Las tarifas/modelos/APIs y planes de proveedores cambian. Configurarlos con datos vigentes, revisar consumos y activar solo lo necesario. Los límites de IA son estimados por empresa y no sustituyen topes globales del proveedor. No se ha medido carga real de 5.000 mensajes/mes ni tiempos de respuesta en Railway.

## Elementos no acreditados como completados

La aceptación end-to-end Railway, migración del equipo real, políticas de borde reales, integraciones con credenciales, correos/mensajes autorizados, consumo y restauración en vuestro entorno están pendientes. No se omiten ni se califican como superados. Mientras tanto se puede realizar despliegue inicial seguro y pruebas controladas siguiendo el manual, con comunicaciones y escrituras externas apagadas.

## Herramientas heredadas no habilitadas en el panel separado

Se conserva su código local. Los flujos principales de catálogo/ficha/CRM de lectura, importación de activos, redacción de campaña y configuración V3 utilizan trabajos privados. Algunas herramientas secundarias del panel antiguo todavía llaman directamente a conectores: extracción documental con IA, OneDrive, clasificación de comunidad, cambios manuales de CRM y comprobación de canales desde ese panel. Su puente completo al trabajador privado **no está completado para Railway en esta v1.0**. Pueden devolver una denegación de integración al carecer el HTTP de secretos; no se elimina esa protección para hacerlas aparentar operativas. Mantenerlas sin activar y validarlas/adaptarlas en una actualización posterior. Las comprobaciones de conexiones principales se realizan desde `/v3`.

Las aperturas/clics de correo dependen del proveedor de seguimiento autorizado. El receptor mínimo de esta entrega se centra en Meta y contenidos aprobados; no acredita el webhook opcional heredado Mailgun/otros proveedores en Railway. SMTP/IMAP por sí solos no demuestran lecturas. El seguimiento de respuestas sí usa los mensajes recibidos; no mezclar ambos estados.
