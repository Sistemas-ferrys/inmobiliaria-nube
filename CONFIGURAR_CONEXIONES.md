# Conexiones y activación progresiva

## Lo que se conserva

La exportación/importación recupera usuarios, verificadores de contraseña, permisos, ocho empresas, conversaciones, contactos, campañas, registros laborales, colas, configuración y archivos auxiliares compatibles. El asistente reutiliza credenciales guardadas en los servicios/archivos/bóvedas originales. No se te pide reconfigurar Odoo/Asana/correo desde cero. El PC original no se modifica.

En Railway se generan únicamente nuevas claves de infraestructura cuando faltan (roles PostgreSQL, sesiones, MFA, cifrado, respaldo/pasarela) y los nuevos dominios/redes. Una bóveda existente conserva **su clave original**, no una clave de ejemplo. Guarda también el archivo de variables generado fuera del repositorio. La copia cifrada de bases hecha por mantenimiento no conoce todas las variables de otros servicios de Railway: conserva por separado esa configuración y los backups nativos de sus volúmenes.

No se puede comprobar aquí la vigencia de tokens que solo existen en tu instalación. Un estado “configurado” no significa “probado con el proveedor”. Usa las comprobaciones de lectura y anota resultados reales sin copiar secretos.

## Etapas de autorización

| Etapa | Ajustes y efecto |
|---|---|
| Arranque inicial | SIMULATION_MODE=true; SEND_ENABLED=false; EXTERNAL_ACTIONS_AUTHORIZED=false; EXTERNAL_WRITES_ENABLED=false. Sin consultas ni escrituras externas. Sí persiste en las bases del nuevo servidor. |
| Lectura autorizada | En el servicio concreto: SIMULATION_MODE=false y EXTERNAL_ACTIONS_AUTHORIZED=true; mantener SEND_ENABLED=false y EXTERNAL_WRITES_ENABLED=false. Autorizar además HR_READ_AUTHORIZED o MAIL_READ_AUTHORIZED cuando proceda. No es autorización de campañas. |
| Gemini | Modelo/API real, tarifas positivas verificadas, límites; ALLOW_PAID_AI=true en procesos. Requiere autorización técnica expresa y permite coste de llamadas. |
| Escrituras específicas | EXTERNAL_WRITES_ENABLED=true solo donde corresponda y las autorizaciones funcionales adicionales. Para HR, HR_WRITES_AUTHORIZED y el permiso concreto de fichajes/ausencias/aprobaciones. |
| Atención a contactos controlados | SEND_ENABLED=true en procesos, cuenta/empresa/canal verificados y módulo de atención habilitado. Primero tus propios contactos de prueba autorizados. |
| Campañas/difusión | Autorización separada, consentimiento/canal válidos, vista previa e instantánea de aprobación. ENABLE_APPROVED_CAMPAIGNS permanece false hasta aprobar el uso real. |

No basta con cambiar un toggle del panel. No actives flags de envíos mientras SIMULATION_MODE=true: el arranque se cerrará. Los valores son cadenas `true`/`false` en minúsculas. Cada servicio tiene sus propias variables; no compartas todas las credenciales de proyecto con todas las aplicaciones.

## Odoo Online 19

- Fuente comercial: account.analytic.account. Se conserva `migration-fields.json`, x_is_property y el destino comercial; las listas de campos publicables y las aprobaciones no se eliminan. No se da acceso al modelo a través de preguntas libres del cliente.
- Datos conocidos del origen: URL https://patrimonice.odoo.com, base patrimonice. Las claves y los permisos reales se recuperan; JSON-2 y disponibilidad de la API deben volver a comprobarse para la cuenta técnica utilizada.
- Variables comerciales en **procesos**: ODOO_URL, ODOO_DB, ODOO_LOGIN, ODOO_API_KEY y las de mapeo/política conservadas. `ENABLE_ODOO_CONNECTOR=true` cuando se configure/valide este conector. No ponerlas en comercial/webhooks.
- Personal utiliza sus variables **HR_ODOO_URL**, **HR_ODOO_DB**, **HR_ODOO_API_KEY**, con usuario de mínimo privilegio y acceso a los modelos HR necesarios. Se conservan las que existan; no copies una clave comercial maestra para arreglar permisos.
- Empresas: 24,26,27,28,29,30,31,50. Verificar los IDs reales y acceso del técnico; no conceder permisos faltantes de forma automática. Las propiedades sin company_id no se publican indiscriminadamente: requieren asignación/regla comercial explícita.
- En `/v3`, usar “Comprobar ocho empresas” y “Comprobar Odoo, Asana y correo”. Se ejecutan como trabajo privado. Requieren activar lectura en procesos. “Incorporar empresas verificadas” es decisión administrativa explícita y modifica el alcance de ese administrador, no el de todos los usuarios.
- La importación de empleados en odoo-personal utiliza identificadores estables por empresa/Odoo ID. Actualiza cada 15 minutos; la sincronización procesa su cola periódicamente. Si Odoo falla, se conservan los registros locales y se marca revisión, sin inventar perfiles.
- Para iniciar importación real: lectura autorizada en odoo-personal, HR_READ_AUTHORIZED=true, HR_IMPORT_EMPLOYEES=true, HR_IMPORT_COMPANY_IDS con las empresas autorizadas. Mantener escrituras desactivadas. En personal y personal-admin autoriza la lectura si van a consultar/refrescar Odoo directamente. El administrador debe emitir accesos tras verificar perfiles importados; no se fabrican empleados locales.
- Solo después de comprobar fichajes legítimos/colas, autoriza escrituras en odoo-personal mediante EXTERNAL_WRITES_ENABLED=true, HR_WRITES_AUTHORIZED=true y únicamente HR_ATTENDANCE_WRITES, HR_LEAVE_WRITES, HR_APPROVAL_WRITES que se hayan aprobado. Puede que las acciones iniciadas desde las webs también necesiten sus permisos de lectura/escritura específicos: no ampliar una credencial a todos los servicios.
- El programa no modifica contabilidad ni facturas para esta migración. No considera confirmado un horario ausente ni un saldo que el conector no puede demostrar.

## Asana

Mantener ASANA_TOKEN y los IDs originales en procesos; usuarios/proyectos son identificadores oficiales, no nombres inventados. La lectura `/users/me` valida identidad sin crear tareas. Habilitar por separado la creación autorizada de revisiones, informes de captación o seguimiento. Si Asana falla, conservar pendientes.

Se conservan las tareas/informes y la lógica de seguimiento existente (15 días de seguimiento y recordatorios a 3 días cuando corresponda). Las tareas y subtareas de campaña no deben interpretarse como una autorización para volver a enviar mensajes al cliente.

## Gemini

No depende de ChatGPT Plus, de Ollama ni de una sesión del PC. Hace falta una clave **Gemini API** autorizada y un modelo disponible en vuestra cuenta. No se fija un identificador próximo a retirarse sin verificarlo: AI_MODEL empieza `pending-configuration` y no puede autorizarse con ese valor.

1. En procesos define GEMINI_API_KEY de forma privada (o bóveda desde `/v3`, que la envía cifrada al trabajador).
2. Comprueba en la documentación/cuenta Google el modelo, región/condiciones de datos y precios vigentes. Define AI_PROVIDER=gemini, AI_MODEL con ese nombre y el modelo equivalente en Configuración → IA del panel; la configuración guardada en PostgreSQL prevalece sobre valores de arranque.
3. Configura tarifas positivas en `input_microusd_per_million` y `output_microusd_per_million`, además de límites diarios/mensuales de llamadas, tokens y coste. Son **microdólares por millón de tokens**: un precio P USD por millón se representa como P×1.000.000. No pongas cero fingiendo que no hay coste. Las cuotas son estimadas y por empresa; añade límite/alertas globales del proveedor.
4. Autoriza lectura/API en procesos, ALLOW_PAID_AI=true y prueba una consulta sintética, todavía sin envíos al público. Evalúa latencia, seguridad y cuota. Las respuestas factuales filtradas y las derivaciones no desaparecen porque falle el modelo.

La migración conserva un historial de ajustes previos y cambia los proveedores/fallbacks que dependían del equipo local por Gemini con fallback remoto apagado. No elimina las opciones de IA del modo local.

## IMAP y SMTP

Se conserva consultas@patrimonioplus.com y los servidores configurados, normalmente imap.dondominio.com:993 TLS y smtp.dondominio.com:465 SSL o :587 STARTTLS. No es necesario mover la firma al servidor IMAP: la firma HTML pertenece a cada remitente SMTP del programa.

- `CONNECTIONS_PRIVATE_JSON` contiene cuentas e inboxes con referencias a variables, sin contraseñas en línea. El asistente recupera este JSON del origen.
- Lectura: servicio correo, MAIL_READ_AUTHORIZED=true y autorización de lecturas. Requiere INGRESS_PROCESS_FROM con fecha ISO y zona (`2026-12-09T00:00:00+01:00` es ejemplo, elige el corte real). No cambies un cursor para releer campañas antiguas indiscriminadamente.
- Es un lector readonly BODY.PEEK por UID/UIDVALIDITY. Guarda primero copia cifrada en PostgreSQL; no depende de la marca “no leído”. Los tamaños excesivos/formato desconocido van a revisión y el original permanece en el buzón.
- Configura authserv_id del servidor Authentication-Results real y verifica que el MTA elimina cabeceras falsificadas con ese nombre. Un DKIM “pass” escrito por el remitente no autentica el mensaje. Si no puede demostrarse la cadena de confianza, conservar y revisar sin responder.
- Las referencias de credenciales del origen se reutilizan en correo y procesos. Si se añade **una cuenta nueva** desde la interfaz, el secreto llega a la bóveda de procesos; correo es otro servicio: su referencia IMAP/Gmail correspondiente debe añadirse también en sus Variables de Railway por el administrador. No comparte el volumen privado del trabajador. Nunca copies una bóveda en claro.
- No activar además ENABLE_PRIVATE_EMAIL_RECEPTION en procesos mientras correo lea ese mismo buzón: debe existir un solo lector operativo. Las claves de cifrado de las copias de correo y el trabajador deben coincidir; conservar las del origen y comprobar reprocesado de una notificación controlada antes del corte.
- Envíos reales: solo procesos, autorizado y cuenta correcta; se conserva firma HTML, referencias/hilo y adjuntos. Que SMTP acepte el mensaje no demuestra entrega al destinatario ni lectura.

## Gmail API

El adaptador oficial está implementado, probado con respuestas simuladas y **pendiente de OAuth real**. No es obligatorio si ya usas IMAP/SMTP. No se abre un navegador del servidor ni se presupone que una cuenta Gmail permita SMTP con su contraseña normal.

Requiere cliente OAuth de Google, consentimiento/ámbitos autorizados y refresh token. En las cuentas JSON técnicas se configura provider=gmail, address, process_from con zona, y referencias client_id_env/client_secret_env/refresh_token_env a variables privadas GMAIL_CLIENT_ID/GMAIL_CLIENT_SECRET/GMAIL_REFRESH_TOKEN, además del ID, empresa y enrutamiento existentes. El formulario simplificado de cuentas sigue configurando SMTP/IMAP: OAuth se configura por administrador en Variables/JSON privado, no en un campo que muestra tokens.

Valida primero `/profile` contra el correo configurado. Lectura inbox paginada acotada; fecha de arranque explícita; mensajes persistidos antes del avance. Probar renovación del token, volumen del buzón, paginación y permisos en un entorno autorizado antes de usarlo diariamente. Si caduca el cursor/token o Google exige verificación, el servicio registra revisión; no declarar que está leyendo correctamente. No copiar a correos reales el contenido de pruebas.

## Telegram

Conservar bots/cuentas y tokens, en procesos o bóveda privada. En `/v3` se guardan cuentas desactivadas; se verifica getMe/getWebhookInfo sin consumir mensajes. No iniciar dos lectores del mismo bot: detener el piloto antiguo/instalación Windows antes de habilitar telegram_receive en Railway. Los locks locales no coordinan dos servidores distintos. Mantener una sola réplica.

Recibir requiere autorización de lectura y módulo por empresa; contestar exige además telegram_reply, SEND_ENABLED y reglas del chatbot. La prueba inicial es con dos chats privados autorizados, verificando memoria y separación. La atención manual/pausa no debe reactivar por sí sola el bot.

## WhatsApp Cloud API

Se mantiene preparado y desactivado mientras falten acceso/verificación Meta. Solo API oficial: nada de WhatsApp Web. Configurar Phone Number ID, WABA/empresa, token por cuenta, versión Graph vigente, META_APP_SECRET y META_VERIFY_TOKEN. El receptor público es `https://DOMINIO-WEBHOOKS/webhooks/meta`; configurar en Meta suscripción/autorización y comprobar challenge, firma y recepción antes de habilitar respuestas.

META_APP_SECRET/VERIFY_TOKEN son del receptor; los tokens de envío META_TOKEN_* solo del trabajador privado. Fuera de la ventana permitida, usar plantilla oficial aprobada y consentimiento válido; se exige habilitación expresa ALLOW_WHATSAPP_TEMPLATES con los demás permisos. La capacidad de coexistencia con la app de Elena y los grupos depende de Meta/proveedor/cuenta; no se ha probado ni garantizado para un número personal. No mover un número sin comprobar esa compatibilidad.

## Idealista y Fotocasa

Esta entrega utiliza las **notificaciones por correo que realmente lleguen**, autentica/orienta la consulta y deja casos sin datos en revisión. No garantiza leer todos los mensajes del inbox si el portal no notifica por correo. No hace scraping ni automatiza navegadores en Railway.

Recibe varias notificaciones controladas reales para probar formatos. Si el cliente solo da teléfono, no iniciar WhatsApp sin permiso válido/plantilla cuando corresponda. Si no hay canal utilizable, revisión humana; nunca inventar email/teléfono ni declarar contestado en el portal.

Publicación XML/API y lectura completa de inbox dependen de la pasarela, contrato y especificación exacta autorizada por cada portal. Se conserva el trabajo existente; **no se certifica una pasarela XML universal ni una API privada de inbox inexistente**. Mantener desactivado lo que requiera validación comercial/técnica externa. El aviso por email no sustituye un alta de pasarela.
