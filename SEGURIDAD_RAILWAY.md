# Seguridad en Railway

## Fronteras

`comercial` y `personal-admin`: dominio HTTPS con reglas de borde por IP **y** autenticación individual/MFA. No basta con esconder un enlace ni con enviar una cabecera. La aplicación ignora X-Forwarded-For para decidir permisos y exige OFFICE_CIDRS; mantiene cerrado el acceso hasta EDGE_IP_RULES_CONFIRMED=true. Railway debe imponer previamente la lista en **todos** los dominios del servicio.

Orden de reglas: ALLOW Client IP dentro de los CIDR IPv4 de oficina; después BLOCK incondicional de toda petición restante. Una comparación negativa aislada no es una lista cerrada. Si el plan/cuenta no ofrece reglas o no se verifica su comportamiento, los paneles privados no se publican: mantén la confirmación en false y utiliza un acceso privado seguro antes de continuar. Nunca autorices 0.0.0.0/0. Para IP dinámica, VPN corporativa con salida fija o actualización controlada de la lista; no abrir todo Internet.

`personal`: portal público HTTPS con contraseña/activación, MFA, sesión y permisos propios. No registra rutas administrativas. `webhooks`: receptor técnico mínimo con validación de firma de Meta; sirve además únicamente dossiers publicados y enlaces explícitos de documentos/imágenes. No expone administración ni conversaciones. Los procesos, mantenimiento y bases no tienen dominio ni proxy TCP público.

La comprobación de cabeceras dentro de la aplicación es defensa adicional; la restricción principal es la regla de borde. Antes de abrir el servicio, ensaya desde una conexión externa incluso intentando falsificar X-Real-IP. Si atraviesa el borde, detén la publicación y no marques el perímetro como validado.

## Identidad y MFA

Se reutiliza la contraseña ya guardada. Después del primer factor no hay sesión de aplicación utilizable: se exige TOTP de seis cifras de una aplicación Authenticator. En el primer acceso se muestra una clave para introducir manualmente y ocho códigos de recuperación, una sola vez. Guarda estos códigos fuera del programa. La clave TOTP se almacena cifrada con MFA_ENCRYPTION_KEY; los códigos de recuperación solo como huellas. Relojes del móvil y servidor deben estar sincronizados. La misma cifra TOTP no se acepta de nuevo.

Cambiar contraseña, rol, empresa/alcance o época de sesión invalida las sesiones correspondientes. Las cookies son seguras/HttpOnly, con separación de audiencia comercial/Personal/administración. El perfil público limita incluso un usuario de RR. HH. a su propia identidad laboral Odoo. Un administrador técnico sin ID laboral puede gestionar Personal por el panel privado, pero no fichar ni figurar como empleado.

Si se pierden tanto el autenticador como los códigos, hace falta recuperación administrativa tras comprobar identidad: no se incluye un bypass público ni una contraseña maestra. Protege las claves de cifrado; regenerarlas a ciegas inutiliza semillas o bóvedas conservadas.

## Credenciales y datos

El asistente escribe archivos privados fuera del repositorio, con ACL en Windows/modo restrictivo en Linux. El importador conserva las claves de los servicios existentes y separa conectores del proceso HTTP. Las nuevas claves de infraestructura se generan solo si faltan. Variables de Railway se transmiten por stdin mediante CLI, sin poner sus valores en argumentos o informes.

Cada entorno Railway y sus miembros de equipo constituyen una frontera de confianza. Solo administradores autorizados deben poder cambiar variables, ejecutar SSH o acceder a copias. No alojes código de terceros no confiable dentro del proyecto: compartiría su red privada. Los procesos web usan roles sin poderes de superusuario y sin DDL. Solo mantenimiento recibe las URL de propietario de las bases. La aplicación ejecuta como UID 10001; el ENTRYPOINT usa root exclusivamente para permisos de montaje y después baja privilegios.

Se conservan listas de campos publicables, aprobación comercial, límites de contexto y guardas de respuesta. Los datos laborales y contables no son herramientas del chatbot. La IA no recibe acceso SQL libre, credenciales ni documentos privados. No se habilita texto generado sin filtrado por quitar una protección.

SIMULATION_MODE bloquea integraciones externas, no es una base de pruebas desechable. Para autorización gradual se necesitan simultáneamente permisos de servicio, módulo/cuenta/empresa y reglas de negocio. La recepción y el almacenamiento no implican permiso para enviar campañas. Una entrega incierta no se reenvía a ciegas.

## Dependencias y revisión

Consulta INFORME_VALIDACION.md para resultados y hallazgos del analizador estático. Ausencia de avisos de dependencias no equivale a auditoría independiente ni garantiza seguridad futura. Revisar periódicamente versiones y precios/API, renovar tokens y probar recuperación. Configura alertas de errores, uso y respaldo. No imprimir cuerpos de mensajes, cabeceras Authorization ni excepciones de proveedor con secretos.

Referencias oficiales consultadas: https://docs.railway.com/networking/edge-rules · https://docs.railway.com/networking/public-networking · https://docs.railway.com/volumes/backups
