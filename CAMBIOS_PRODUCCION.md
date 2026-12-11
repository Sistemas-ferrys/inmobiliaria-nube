# Cambios · Producción v1.0

Se conserva la base acumulada V3: Personal, calendario laboral, correcciones, ausencias, informes, chatbot común, memoria, campañas, contactos, captación, análisis, integraciones y herramientas locales. No se ha reconstruido la aplicación ni modificado Jarvis.

Cambios imprescindibles para Railway:

1. Un Dockerfile y un arranque por función; se separan dos bases PostgreSQL, aplicaciones web, receptores, procesos e infraestructura de mantenimiento. El servidor de producción no usa `host.docker.internal`, WhatsApp Web ni un modelo alojado en Windows.
2. Gemini configurable, apagado hasta autorizar llamadas y configurar modelo y tarifas. Se conserva cifrada y en el historial de migración la configuración anterior de Ollama. La compatibilidad local permanece.
3. MFA TOTP sobre los usuarios y verificadores existentes, semillas cifradas, códigos de recuperación de un uso, caducidad, límites persistentes, bloqueo de repetición y sesiones separadas. Un administrador técnico de Personal no se convierte en empleado.
4. Restricción adicional de origen/IP y cierre del panel hasta confirmar reglas de perímetro. Portal Personal y receptor técnico separados de administración.
5. Migración aditiva `009_production_security.sql`, marcador `production-1.0`, roles PostgreSQL limitados y denegación del acceso a MFA al trabajador comercial.
6. Exportación cifrada desde la instalación original, recuperación de configuraciones/credenciales, restauración solo sobre bases vacías y semillas cifradas de archivos auxiliares. La bóveda de conectores privados se separa de la web. No se reutilizan certificados de localhost como certificados de Railway.
7. Copias de ambas bases con snapshot consistente, restauración de comprobación, cifrado e integridad. Copia diaria opcional desde mantenimiento. Las copias nativas de los volúmenes y variables de Railway siguen siendo necesarias.
8. Recepción de correo supervisada e independiente de los envíos; adaptador Gmail OAuth/API además de IMAP/SMTP. Gmail permanece pendiente de autorización real. Los adjuntos publicados pueden recuperarse de forma acotada al estar los volúmenes de los servicios separados.
9. Receptor público mínimo de Meta, reenvío privado acotado de dossiers/documentos ya publicados, sin publicar APIs administrativas.
10. Validación de integridad, diagnóstico, actualización con respaldo previo y restauración en bases nuevas. No se sobrescriben archivos privados con ejemplos.

Los servicios que carezcan de credenciales pueden quedar apagados funcionalmente sin impedir el uso de los demás. No se han activado campañas, difusión ni escrituras nuevas por instalar esta entrega.

Se adaptaron también las consultas de catálogo/ficha y opciones/lectura de CRM a la cola privada, así como la redacción de campañas. El resultado se obtiene con sesión/empresa/actor autorizados y no requiere colocar la clave de Gemini ni Odoo en la web. La gestión de usuarios del panel separado limita empresas a las verificadas y al alcance del administrador.
