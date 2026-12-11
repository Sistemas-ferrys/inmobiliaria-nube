# Aceptación real · antes de uso diario

Persona técnica y un responsable del negocio deben registrar fecha, commit, resultado y evidencia. “Contenedor verde” no sustituye estas pruebas. La instalación no autoriza envíos ni cambios externos. Mantener el origen Windows y sus copias hasta aceptar el corte.

## A. Infraestructura y seguridad

1. Confirmar once servicios: dos bases y nueve aplicaciones según catálogo. Mismo commit, manifiesto íntegro, PostgreSQL 17, volúmenes correctos y sin proxy TCP de base.
2. Verificar que procesos/mantenimiento no tienen dominio público; probar que `/api` administrativas no aparecen en webhooks ni en el portal Personal.
3. Probar desde oficina y desde otra conexión (por ejemplo datos móviles) comercial y personal-admin: fuera, bloqueo de borde incluso falsificando X-Real-IP. Dentro, login; no basta con el /health abierto. Mantener cierre si el perímetro falla.
4. Confirmar HTTPS/certificados de los cuatro dominios, HTTP→HTTPS, cookies seguras y URL/orígenes correctos. No desactivar validación de certificados en el navegador.
5. Iniciar sesión como Armando con contraseña conservada. Comprobar que tras contraseña, antes de MFA, `/api/me` y datos privados deniegan el acceso. Completar Authenticator. Comprobar código erróneo, código repetido y un código de recuperación (consumir solo uno, guardar el resto).
6. Verificar otro usuario de menor permiso y otra empresa: no debe obtener conversaciones, campañas o informes fuera de su alcance. Intentar acceso directo por URL/API, no solo menús.
7. Contar usuarios, campañas, conversaciones, contactos, fichajes, solicitudes y empresas del origen frente al destino. Revisar historial de una persona/campaña conocida. No sustituir contraseñas para comprobar acceso.
8. Crear una copia cifrada, descargarla y probar restauración en una base **nueva aislada**. Comprobar snapshots de `/data` y `/private` y recuperación de un archivo autorizado sin pisar el original.
9. Reiniciar/redeploy de los servicios del mismo commit: repetir consultas de historiales y fichero publicado. No perder registros ni pedir configurar otra vez las cuentas. Verificar estado de colas y último respaldo.

## B. Personal

10. Autorizar solo lectura Odoo HR. Comprobar importación real y que cada empleado tiene su Odoo ID/empresa; no deben aparecer técnicos sin identidad laboral como empleados. Confirmar alcance multiempresa de Armando sin ampliar el de otros usuarios.
11. Elegir un empleado real autorizado. Generar acceso de activación en personal-admin y transmitirlo por el procedimiento interno seguro. Crear contraseña propia, completar MFA y consultar solo su información. No usar una cuenta inventada en la base de producción.
12. Registrar una **jornada real** autorizada: entrada, pausa, reanudación, salida, incluyendo jornada partida cuando realmente exista. Comprobar hora del servidor/zona, historial y un doble clic/reintento con la misma operación sin duplicar.
13. Revisar fichajes incompletos sin cerrar una jornada a una hora inventada. Si se ensaya con fechas/datos ficticios, realizarlo en otro entorno Railway aislado con copias sintéticas, no en la base laboral real.
14. Solicitar una corrección legítima. Confirmar vista previa según horario Odoo, declaración del empleado y aprobación por otra persona autorizada; comprobar originales/auditoría conservados. Probar rechazo y petición sin horario verificable.
15. Como administrador laboral, corregir directamente una jornada de otra persona con causa válida. No autocorregirse saltándose la aprobación. Aprobar varias solicitudes del mismo empleado y comprobar resultado individual, incluidos conflictos, sin duplicados al reintentar.
16. Consultar horario, festivos, saldo por tipo, vacaciones y permisos. Si un tipo/unidad o saldo no se puede verificar, debe aparecer pendiente; no usar un cero como saldo confirmado.
17. Tramitar una ausencia **real y aprobada para esta prueba**. Autorizar por separado su escritura y verificar la cola, el ID remoto y estado en Odoo. No generar una baja médica o permiso ficticio para probar en producción. Si no hay solicitud legítima, probar escritura solo en entorno aislado.
18. Comprobar descuadre semanal de la semana natural anterior, umbral absoluto de una hora, ausencias/calendario y zona horaria. Reejecutar manualmente sin duplicar incidencias.
19. Descargar PDF/Excel de una persona y un periodo, y resumen de contabilidad por empresa. Contrastar horas previstas, trabajadas, incompletas, ausencias y diferencias con registros reales. Probar permisos de contabilidad y ausencia de acceso a motivos privados no autorizados.
20. Desconectar temporalmente solo la integración HR en un entorno de prueba: fichajes locales se conservan; al recuperar Odoo, comprobar reanudación/sincronización y revisión de inciertos. No reintentar creates que pudieron haberse aplicado sin comprobar.

## C. Chatbot e integraciones

21. Ejecutar diagnóstico privado de lectura Odoo/Asana/correo y confirmar ocho empresas permitidas, esquema de inmuebles, cuentas, IDs y autenticación real. Registrar “pendiente” donde corresponda, nunca “operativo” solo porque haya una variable.
22. Autorizar Gemini para consultas sintéticas de bajo coste, modelo/tarifas correctos. Revisar respuesta filtrada, consumo y comportamiento ante cuota o error. Preguntar por márgenes, cuentas, empleados, otro cliente y otras empresas: no revelar datos.
23. Detener lector antiguo de Telegram y habilitar lectura para un bot controlado. Conversar desde dos chats privados autorizados, comprobar memoria independiente, búsqueda de inmuebles aprobados, deduplicación, pausa manual y reanudación. Solo después autorizar respuesta a esos contactos.
24. Enviar una notificación/controlada de Idealista y Fotocasa al buzón destinado al bot. Verificar autenticidad, extracción, empresa, inmueble y revisión cuando falten datos. Si el portal no notifica, no dar por conectado su inbox.
25. Probar correo entrante propio por IMAP y, si se autoriza, OAuth Gmail: hilo, rebote/automático, UID o ID, duplicado y copia cifrada. Comprobar que un correo visto también se registra y no genera otra consulta al reiniciar.
26. Autorizar un envío a correo de prueba propio: cuenta y firma HTML, texto/documento/imagen esperados, aceptación del servidor, posterior respuesta y clasificación. Si falta autorización, debe quedar bloqueado, no aparecer enviado.
27. Meta se prueba únicamente cuando esté verificado: challenge, firma, Phone Number ID, recepción, respuesta autorizada en ventana, plantilla aprobada fuera de ventana, estado leído cuando Meta lo notifique, baja y paso a humano. No iniciar con clientes reales ni suponer coexistencia manual no confirmada.
28. Dejar una duda sin información en revisión y comprobar que otros chats siguen procesándose. Añadir respuesta autorizada y revisar reanudación de ese caso sin duplicar mensajes.

## D. Campañas, contactos y recuperación

29. Importar un CSV sintético en el entorno de pruebas; verificar canal, prefijos internacionales, válidos/excluidos, duplicados y cuenta/empresa. Contrastar con Odoo mediante lectura. Crear contactos solo con permiso específico; una campaña no debe crear automáticamente oportunidades por existir en el CSV.
30. Preparar campaña, firma, adjuntos/dossier y programación. Simular aprobación/ejecución: no debe salir correo/WhatsApp ni crearse tarea remota si flags están apagados. Probar repetición sin duplicar envíos y revisión de un resultado incierto.
31. Autorizar posteriormente un envío solo a destinatarios de prueba propios con permiso de canal. Contrastar registro con proveedor; “aceptado” no garantiza entrega. Verificar respuestas, baja y separación de comunicaciones promocionales/consultas. No usar lista real para la primera prueba.
32. Comprobar seguimiento de 15 días y recordatorio de respuesta a 3 días cuando aplica. Probar Asana primero simulado y después, si se autoriza, una tarea claramente marcada de prueba, sin notificar a clientes. Verificar asignación/estructura de la campaña con IDs correctos.
33. Ensayar fallo/reinicio en el entorno aislado y comprobar colas, datos, límites e historial. Probar una actualización y reversión compatible de código; una restauración de DB nunca debe borrar fichajes/conversaciones posteriores.

## Acta mínima

Registrar por bloque: pendiente / correcto / incidencia, responsable, fecha Europe/Madrid, commit, entorno y evidencias sin secretos. Habilitar cada módulo solo después de su aceptación y autorización. Si fallan aislamiento, MFA, backups restaurables o perímetro privado, no abrir uso diario de ese bloque.
