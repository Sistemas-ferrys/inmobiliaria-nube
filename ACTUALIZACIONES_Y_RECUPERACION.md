# Actualizaciones, copias y recuperación

## Qué protege cada copia

| Copia | Contenido | Límite |
|---|---|---|
| Exportación Windows updater.transfer | Bases, inventario Compose, código/configuración originales, volúmenes auxiliares y huellas | Se ejecuta en el equipo origen; no se ha ejecutado aquí sobre tu instalación real |
| ops.backup en mantenimiento | Dos pg_dump consistentes, huellas por tabla, configuración de ese proceso, versión e integridad; cifrado | No puede leer los volúmenes/variables de todos los otros servicios Railway |
| Backups nativos Railway | Volúmenes PostgreSQL y volúmenes auxiliares seleccionados | Hay que activarlos y comprobarlos; son del entorno/proyecto, no sustituyen copia externa |
| Repositorio y archivo privado de variables | Código exacto por commit y claves/configuración de servicios | El archivo privado nunca va al repositorio; guardar también claves de cifrado separadas |

BACKUP_KEY es imprescindible para descifrar; no está dentro del backup. Guarda en una ubicación protegida externa a Railway una copia de claves, variables y backups cifrados. No incluyas bases reales en ZIP distribuidos.

## Copia manual y diaria

```powershell
railway ssh --service mantenimiento python -m ops.backup create
```

La orden crea una copia consistente de cada base, utiliza restauraciones en bases temporales de comprobación, compara huellas de filas, cifra y comprueba el descifrado. Si falta espacio, clave, permiso de crear bases temporales o cliente compatible, falla sin declarar éxito. Las bases temporales de comprobación son las únicas que elimina automáticamente.

El resultado JSON indica `databases_verified_by_restore=true` y **`native_volumes_verified=false`**: no significa que se hayan verificado todos los archivos de los otros servicios. Haz también snapshots de `/data` y `/private` y protege variables. Descarga el archivo cifrado mostrado del volumen de mantenimiento y verifica su SHA-256 local con `Get-FileHash`.

AUTOMATIC_BACKUP_AUTHORIZED=true en mantenimiento activa la misma operación al arrancar y cada 24 horas. Revisar estado/logs y alertar si falla; el proceso no borra automáticamente respaldos anteriores. Configurar retención/espacio de forma consciente. No confiar solo en que /health responde: consultar el estado de la última copia y probar recuperación periódicamente.

## Actualización futura de Railway

1. No sobrescribir directorios del PC ni reinstalar bases. Confirmar commit anterior, commit nuevo, manifiesto y migraciones; no auto-deploy durante una migración incompatible.
2. Mantener la recepción bajo control y poner el sistema en mantenimiento coordinado. Suspender los productores/escritores afectados y acceso de fichaje durante el corte; no cerrar una jornada abierta inventando su salida. Registrar el intervalo de mantenimiento. Si hace falta seguir recibiendo, almacenar en los proveedores hasta recuperar los lectores; no confirmar recepción sin persistencia.
3. Crear backup cifrado verificable y snapshots nativos de bases/archivos; conservar variables y configuración de cada servicio. Anotar recuentos/últimos registros. Las dos bases se copian coherentemente por separado, no con una transacción global entre servidores.
4. Desplegar el commit nuevo solo en mantenimiento. Autorizar MIGRATION_AUTHORIZED=true. Ejecutar `railway ssh --service mantenimiento python -m ops.update`. La herramienta verifica integridad, hace respaldo previo y aplica migraciones idempotentes. Si falla, detener el avance y conservar diagnóstico/respaldos. No seguir reconstruyendo todos los servicios a ciegas.
5. Tras migrar, desplegar ese mismo commit en los servicios afectados conservando volúmenes, bases y variables. El catálogo no cambia identidades ni sustituye secretos por ejemplos. Revisar salud, autenticación/MFA, usuarios, ocho empresas, historiales y colas.
6. Ejecutar aceptación real. Retirar autorización de migración, reabrir accesos y habilitar únicamente las funciones que ya estaban autorizadas en ese entorno. No volver a aplicar variables de arranque inicial sobre una producción que ya usa envíos reales: el asistente de primera migración establece modo seguro deliberadamente.
7. Conservar acta de versión/fecha/resultados y respaldo. No llamar éxito a una actualización cuya aceptación falló.

## Reversión de código

Una reversión a un commit previo no debe restaurar de forma automática un backup de datos antiguo. Si la migración es solo aditiva y el código previo es compatible, cambiar a la versión anterior de los servicios afectados y conservar la base con sus registros nuevos; comprobarlo primero en entorno aislado. Las herramientas históricas Restaurar.ps1 pertenecen al despliegue Windows, no sustituyen esta recuperación de Railway.

No modificar manualmente un marcador de versión para saltarse una incompatibilidad. Si la versión anterior no entiende el esquema nuevo, mantener cerrado el módulo afectado y restaurar aparte. No aplicar una reversión parcial peligrosa.

## Restaurar datos sin perder registros posteriores

Se restaura **solo en una base nueva/vacía**; nunca sobre una que ya contiene datos. Prepara otra base PostgreSQL 17 privada, protege también el estado actual y configura en mantenimiento RESTORE_DATABASE_URL con la URL privada del **nuevo destino**, manteniendo la BACKUP_KEY adecuada.

```powershell
railway ssh --service mantenimiento python -m ops.backup restore /backups/ARCHIVO.ppbackup --group commercial --confirm-empty
```

Para Personal: `--group personal` en otro destino vacío. Comprueba huellas, cuentas, roles y datos. Un archivo alterado o destino no vacío se rechaza. Reaplicar roles con el migrador sobre los nuevos destinos antes de usar las aplicaciones.

Si existen fichajes, conversaciones o envíos posteriores al backup, **no cambies las URL de los servicios a la copia antigua sin conciliación**. Trabaja con ambas bases, exporta/compara las novedades y autoriza una recuperación consistente. Nunca reejecutar automáticamente envíos aceptados/inciertos por restaurar una cola antigua.

Para archivos auxiliares, usar snapshots nativos o las semillas cifradas hacia un volumen nuevo vacío. No pisar archivos nuevos. Las bases y los volúmenes deben corresponder al mismo punto de recuperación y mantener las claves que los cifraron. Conservar el origen hasta verificar la recuperación completa.

## Pruebas de recuperación de esta entrega

Se han ejecutado restauraciones PostgreSQL aisladas de copias cifradas, rechazo de archivos dañados/destinos no vacíos, migración repetida del esquema anterior y restauración conservadora de archivos auxiliares. La exportación del PC real, snapshots Railway y reversión de un despliegue Railway vivo siguen siendo pruebas del procedimiento de aceptación: no se han realizado desde aquí.
