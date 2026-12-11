# Avance acumulado — 9 de diciembre de 2026

**No es la entrega final instalable. No aplicar sobre producción.**

## Base y conservación

Se ha comprobado nuevamente el RAR original (`0fadd902c3df634b576d3c709688b68479e3eef28e5126ec26835d63c7c97cf1`),
el ZIP fase 6 (`ea50f6584a24570db8e2cc238c1d5a439038aca5ba16f4fa2700b3fa51bbb435`)
y las huellas de sus 51 archivos. Se ha trabajado sobre una copia aislada.
No se han importado las bases reales ni modificado la instalación del usuario.
No se ha accedido a servicios empresariales con sus claves, enviado comunicaciones,
escrito en Odoo ni contratado/desplegado infraestructura.

El entorno temporal se reinició durante el trabajo. Este paquete se ha reconstruido
sobre la misma base y se han repetido las pruebas indicadas en el informe. Los números
de ejecuciones anteriores NO se trasladan como evidencia de este paquete.

## Cambios implementados

- Perfiles de Personal `legacy`, `employee` y `admin`. El predeterminado sigue siendo
  `legacy`, para conservar el entorno local. En los nuevos perfiles las rutas ajenas
  no se registran en Flask; se impide modificar responsables y horarios locales.
- Sesiones de los nuevos perfiles con audiencias independientes persistidas. Una
  cookie de empleado, incluso renombrada, no autentica en administración.
- Solo identidades vinculadas a Odoo en los perfiles nuevos; sin enlaces por nombre,
  borrado de cuentas ni cambios masivos de contraseña. El administrador debe tener
  una vinculación verificada; no se le asigna automáticamente una identidad.
- Corrección según horario Odoo con vista previa y huella de versión; exige horario
  verificado reciente y confirmación del propio empleado de que es trabajo realizado.
  Descuenta ausencias/festivos conocidos y admite jornadas partidas. Los fichajes
  incompletos, entre días o con tramos incompatibles exigen revisión individual.
  Genera solicitudes; nunca autoaprueba ni escribe por sí sola en Odoo.
- Aprobaciones agrupadas por empleado, cada solicitud con resultado independiente,
  sin autoaprobación y con repetición idempotente. Aprobar puede encolar sincronización
  según los permisos existentes: no equivale a confirmación remota de Odoo.
- Archivo consultable de fichajes; en el resumen de los nuevos perfiles se separan
  los cerrados de más de seis meses. No se elimina historial ni se reduce retención.
- Saldos tipados por ausencia, opcionales con `HR_TYPED_BALANCES=true`, mediante el
  contrato público de Odoo 19. Empresa/empleado verificados, unidad, fuente y fecha.
  Se diferencia cero de falta de asignación o cálculo no disponible. No se calculan
  derechos legales ni se prorratea por jornada parcial. Sigue desactivado por defecto.
- Diagnóstico de incidencias limitado a RR. HH. y sus empresas. Nunca expone payloads
  completos ni errores históricos con posibles datos personales. No ofrece reenvío.
- Cancelación exclusivamente local de solicitudes de ausencia que nunca se hayan
  intentado enviar (cero intentos, sin identidad remota y espejo pendiente coherente).
  Exige confirmación y deja auditoría; repetir no duplica el efecto. Los resultados
  inciertos, conflictos o solicitudes ya enviadas quedan para conciliación con Odoo.
  No cancela ausencias remotas ni reenvía la solicitud histórica de David.
- Interfaz para vista previa/confirmación, aprobación agrupada, búsqueda de empleados
  y archivo. Se conservan las pantallas anteriores para el perfil local legacy.
- `ws` actualizado a 8.23.1, sin cambiar las demás dependencias del lock de Node.
- La política comercial privada deja de copiarse en las imágenes genéricas. Se carga
  desde el archivo preservado o `MIGRATION_POLICY_FILE` en un montaje privado de solo
  lectura. Antes de actualizar imágenes existentes hay que verificar/migrar ese montaje:
  no cambiar los Compose reales manualmente con los ejemplos del paquete.
- Protección adicional para excluir secretos y copias de base de los contextos de build.

## Bloqueos y alcance pendiente

MFA sigue sin implementar. Los nuevos perfiles rechazan su publicación pública y
Railway mientras no se integre y valide. No hay un bypass de esta protección.
Faltan conciliación de bajas/traslados, archivo de solicitudes y revisión integral
adicional de Personal: no se da por terminada la fase 8.

No hay despliegue Railway final, Gmail OAuth ni migración cloud final preparados.
Faltan acceso por IP real, pruebas de imágenes/Docker/Windows/Caddy, certificados,
puertos, integración real y restauración en la infraestructura elegida. Meta continúa
pendiente; no se utiliza WhatsApp Web como sustitución en la nube.
El programa de escritorio antiguo tampoco se certifica: faltan componentes de
credenciales/Selenium en los originales necesarios para una validación completa.

Los instaladores de la base se conservan como código de referencia. Este avance no
contiene un `V3_RELEASE.json` instalable. No ejecutar esos instaladores con este árbol.
La entrega final tendrá que incluir actualizador compatible, copia verificable,
restauración, migraciones y validación específica antes de solicitar autorización.
