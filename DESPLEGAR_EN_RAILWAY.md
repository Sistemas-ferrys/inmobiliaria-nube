# Despliegue en Railway Pro · paso a paso

**Lee primero este documento completo.** No se ha desplegado automáticamente ni tocado tu instalación. Los nombres de servicio siguientes son exactos: el asistente genera referencias a ellos. Este es el procedimiento de esta entrega; no uses los instaladores Compose históricos para instalar Railway.

## 1. Preparar código y acceso

1. Extrae el ZIP en una carpeta nueva, por ejemplo `C:\Inmobiliaria-V3-Railway`. No encima de `Inmobiliaria_Nube`.
2. En un terminal de esa carpeta, con Python 3.12: `python -m ops.release .`. Debe indicar integridad correcta. Este paso solo usa biblioteca estándar.
3. Crea un repositorio **privado** GitHub y sube el contenido de esta carpeta, conservando rutas y archivos de ejemplo. No subas la instalación antigua, archivos privados, exportaciones, claves ni volúmenes. Los archivos `.gitignore` y `.dockerignore` los excluyen, pero revisa antes de confirmar el commit. Guarda el SHA del commit.
4. Instala Railway CLI siguiendo https://docs.railway.com/cli. Si dispones de Node/npm, `npm install -g @railway/cli`. Ejecuta `railway login` y comprueba `railway --version`. No publiques su token.
5. En Railway, entra en tu espacio Pro y crea un **proyecto vacío** dedicado a Inmobiliaria. Selecciona una región europea disponible común a todos los servicios. No ejecutes una plantilla que incluya aplicaciones de terceros. De momento no hay comunicaciones reales.
6. Desde la carpeta nueva ejecuta `railway link`, seleccionando el proyecto y su entorno. `railway status --json` permite confirmar el ID. Apunta ese ID; el asistente lo comprueba antes de guardar variables. No lo confundas con el ID de un servicio.

La configuración vigente de Railway se aplica desde Settings y variables. `railway/services.json` es un catálogo verificable de esta distribución, **no una plantilla importable por Railway**. No añadimos un `railway.toml`/`railway.json` obsoleto: la documentación actual no permite que servicios nuevos opten por ese mecanismo. Configura los servicios una sola vez siguiendo la tabla. Fuente: https://docs.railway.com/config-as-code.

## 2. Crear las bases y los servicios

En el lienzo del proyecto: **New → Database → PostgreSQL**, dos veces. Renombra exactamente `comercial-db` y `personal-db`. Verifica en cada uno:

- Imagen PostgreSQL **17**, familia Debian Bookworm (`postgres:17-bookworm`) o equivalente oficial 17 compatible; no subir mayor a 18 sin actualizar el cliente y probar migración. El respaldo usa cliente 17.
- Volumen persistente montado en la ruta PGDATA que indique la imagen/plantilla. Mantén su configuración válida; no improvises un segundo volumen o base.
- Variables automáticas PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD y DATABASE_URL presentes.
- **Sin TCP Proxy público**: si la plantilla lo creó, elimínalo antes de importar datos. Las referencias generadas usan PGHOST privado. No borres la base ni su volumen al quitar el proxy.
- Configura copia nativa diaria y retención en Backups; no supongas que venía activada. Asegura espacio suficiente.

Crea nueve servicios de aplicación vacíos y conecta cada uno al **mismo repositorio privado**, raíz `/`. Deja inicialmente suspendidos los servicios de aplicación salvo mantenimiento; una base sin migrar causará fallo cerrado y es normal. Configuración de todos los servicios de aplicación:

- Builder **Dockerfile**, ruta `Dockerfile.railway` (también se entrega RAILWAY_DOCKERFILE_PATH como variable).
- **Start Command vacío**: utiliza el CMD y ENTRYPOINT de la imagen. Sobrescribirlo puede saltarse la preparación de permisos. Nunca pongas usuario root para arreglar un fallo.
- Pre-deploy Command vacío: el respaldo/migración utiliza un volumen y se ejecuta en mantenimiento, no en un contenedor efímero pre-deploy.
- 1 réplica, política de reinicio **On Failure**, máximo 10 reintentos, Healthcheck `/health`, timeout inicial 300 s. Desactivar Sleep/Serverless de procesos permanentes.
- Desactiva auto-deploy de GitHub durante la importación y para actualizaciones que exijan migración. Publica siempre un commit revisado y común a todos.

| Servicio | SERVICE_KIND | Volumen | Dominio |
|---|---|---|---|
| mantenimiento | maintenance | `/backups` | Ninguno |
| comercial | admin | `/data` | HTTPS, solo IP de oficina |
| personal | personal | No necesita: datos en personal-db | HTTPS público con login/MFA |
| personal-admin | personal-admin | No necesita: datos en personal-db | HTTPS, solo IP de oficina |
| webhooks | ingress | No necesita: cola en comercial-db | HTTPS público, receptor técnico/contenido aprobado |
| procesos | worker | `/private` | Ninguno |
| correo | mail | No necesita: cola en comercial-db | Ninguno |
| odoo-personal | hr-sync | No necesita: datos en personal-db | Ninguno |
| revision-horas | hr-review | No necesita: datos en personal-db | Ninguno |

Asigna nombres reconocibles a los volúmenes, por ejemplo `copias`, `archivos-comercial`, `archivos-procesos`. Apúntalos: los comandos de archivos usan el **nombre de volumen**, no el de servicio. Activa backups nativos también para `/data` y `/private`. La red privada conecta servicios sin dominios públicos. El comercial escucha también IPv6 para el dominio privado `comercial.railway.internal`.

No se instala Caddy delante de Railway: termina HTTPS el borde de Railway. Los Compose/Caddy locales y sus certificados originales quedan intactos; el nuevo dominio obtiene su propio certificado gestionado.

## 3. Reservar dominios y cerrar los paneles

En Networking genera cuatro dominios, destino puerto **8080**, para `comercial`, `personal`, `personal-admin` y `webhooks`. Apunta sus URL HTTPS completas, diferentes, sin rutas ni barras finales. Los paneles permanecen cerrados por defecto hasta comprobar el perímetro.

En **comercial y personal-admin**, configura Edge Rules:

1. ALLOW: Client IP está dentro de la IPv4 pública de oficina `/32` o los CIDR explícitos autorizados.
2. Después: BLOCK incondicional para toda petición restante, en todos los dominios del servicio.

No añadas excepciones públicas al panel. Los dossiers se sirven por `webhooks`, mediante una pasarela privada acotada. Si no encuentras Edge Rules o tu cuenta no permite estas reglas, **no abras los paneles ni cambies EDGE_IP_RULES_CONFIRMED**. Consulta `SEGURIDAD_RAILWAY.md`.

## 4. Generar solo la nueva configuración de infraestructura

En PowerShell, dentro del ZIP extraído, sustituye los cinco argumentos de este único comando. La IP es la salida pública de la oficina, no la IP privada 192.168.x.x:

```powershell
python -m ops.setup_railway --office-cidrs "TU-IP/32" --commercial-origin "https://TU-COMERCIAL.up.railway.app" --personal-origin "https://TU-PERSONAL.up.railway.app" --hr-admin-origin "https://TU-PERSONAL-ADMIN.up.railway.app" --webhook-origin "https://TU-WEBHOOKS.up.railway.app"
```

El archivo resultante está **fuera del código**, en la carpeta hermana `InmobiliariaRailwayPrivado\variables.private.json`. No lo envíes por chat ni lo subas a GitHub. Contiene claves nuevas de infraestructura y referencias a tus dos bases, sin inventar claves de Odoo/Asana/correo. Reejecutar conserva lo ya generado.

Guarda las variables sin desplegar:

```powershell
.\DESPLEGAR_RAILWAY.ps1 -Proyecto "ID-DEL-PROYECTO" -Configuracion "..\InmobiliariaRailwayPrivado\variables.private.json"
```

Comprueba el ID y escribe APLICAR. Esto utiliza `railway variable set ... --stdin --skip-deploys`, no contrata recursos ni envía mensajes. Si Windows bloquea un script, revisa su contenido y sigue la política de ejecución de tu empresa; no cambies permanentemente la política global.

Despliega **solo mantenimiento**. Su dominio sigue sin existir. Usa el comando estándar de arranque; `/health` es el único recurso HTTP y no ejecuta órdenes.

## 5. Conservar la instalación actual — antes de migrar

Si tienes datos en la instalación anterior, **no ejecutes aún deploy.migrate sobre el destino vacío**: el importador exige dos bases vacías.

En el PC que realmente tiene Docker y la instalación, con esta distribución extraída aparte:

```powershell
python -m pip install -r requirements.updater.lock
.\ops\export_windows.ps1 -Instalacion "C:\Users\USUARIO FERRYS\Documents\Ferrys\Inmobiliaria_Nube" -Destino "C:\Respaldos-Inmobiliaria\Migracion-Railway-01"
```

Usa la ruta real. Detecta grupos/etiquetas Compose, entorno y orden de overlays; pausa temporalmente los servicios para una copia coherente, verifica el respaldo y los reanuda en finally. No borra volúmenes ni modifica la configuración. Puede necesitar espacio abundante y tiempo. Ante error, no continúes con un ZIP parcial.

Obtendrás `migracion-v3.ppbackup` y `recovery.key`. Son sensibles. Guarda otra copia protegida fuera de ese PC y nunca publiques la clave. Solo se envía al nuevo servidor el archivo **cifrado**, mediante el volumen de mantenimiento. Usa el nombre real de su volumen:

```powershell
railway volume files --volume "copias" upload "C:\Respaldos-Inmobiliaria\Migracion-Railway-01\migracion-v3.ppbackup" /migracion-v3.ppbackup
```

En Variables de mantenimiento configura `MIGRATION_BACKUP_KEY` con el contenido de recovery.key por el panel seguro. No lo pegues en un comando, informe ni chat. Mantén SIMULATION_MODE=true. Ejecuta:

```powershell
railway ssh --service mantenimiento python -m ops.import_existing /backups/migracion-v3.ppbackup --confirm-empty-destinations
```

Se exige que ambas bases estén vacías y verifica las huellas de las filas originales después de restaurar. Si falla después de restaurar una de las bases, **no la borra ni reintenta sobre ella**. Conserva origen/backup; revisa el resultado y prepara otros destinos vacíos o concilia con el administrador. No hay transacción atómica entre dos servidores PostgreSQL.

Se preparan en `/backups/reutilizar`:

- `configuracion-original.private.json`: configuración original/effective env, protegido.
- `variables-railway.private.json`: valores recuperados por servicio.
- `comercial-seed.ppbackup` y `procesos-seed.ppbackup`, cuando existían esos volúmenes: archivos persistentes cifrados. No incluyen archivos de bases en el ZIP distribuido.

Descárgalos por el navegador de archivos del volumen o por CLI a tu **carpeta privada**. Ejemplo:

```powershell
railway volume files --volume "copias" download /reutilizar/variables-railway.private.json "..\InmobiliariaRailwayPrivado\reutilizadas.private.json"
railway volume files --volume "copias" download /reutilizar/comercial-seed.ppbackup "..\InmobiliariaRailwayPrivado\comercial-seed.ppbackup"
railway volume files --volume "copias" download /reutilizar/procesos-seed.ppbackup "..\InmobiliariaRailwayPrivado\procesos-seed.ppbackup"
```

Ejecuta de nuevo `ops.setup_railway` con **los mismos cinco argumentos**, añadiendo:

```text
--reuse "..\InmobiliariaRailwayPrivado\reutilizadas.private.json"
```

En esta primera migración los valores del origen importado prevalecen sobre los valores temporales generados, especialmente las claves de descifrado de bóvedas; los nuevos roles PostgreSQL y sus claves de destino se conservan. No utilices --reuse de una instalación antigua como método de actualizar una producción que ya funciona.

Repite DESPLEGAR_RAILWAY.ps1 para aplicar el archivo de variables combinado. Antes de arrancar las aplicaciones, sube cada semilla a su volumen **vacío**, con nombre remoto `seed.ppbackup`:

```powershell
railway volume files --volume "archivos-comercial" upload "..\InmobiliariaRailwayPrivado\comercial-seed.ppbackup" /seed.ppbackup
railway volume files --volume "archivos-procesos" upload "..\InmobiliariaRailwayPrivado\procesos-seed.ppbackup" /seed.ppbackup
```

Las variables SEED_RESTORE_KEY/SEED_RESTORE_AUTHORIZED ya están en el archivo combinado. El primer arranque restaura únicamente si el volumen está vacío y deja un marcador; reintentar no sobrescribe archivos nuevos. No inicies el servicio vacío antes de subir la semilla. Una vez verificada, protege el respaldo y retira la autorización de restaurar en Variables.

Se conserva la configuración local de puertos/redes/certificados dentro de la exportación y en el PC; no se reutilizan rutas Windows, URL locales ni certificados localhost para el nuevo dominio. Odoo/Asana/correo y sus verificadores se recuperan sin pedir sus claves de nuevo. Si el origen usa nombres/formatos no reconocidos, el importador se detiene: no adivina conexiones.

**Instalación realmente nueva:** omite únicamente este apartado 5. No necesitas inventar datos del sistema antiguo.

## 6. Migrar el esquema y arrancar en modo seguro

1. Crea y confirma en Railway snapshots nativos de bases y volúmenes que acabas de importar. Protege también tu archivo de variables privado. No basta con copiar código.
2. En mantenimiento, cambia solo MIGRATION_AUTHORIZED=true, vuelve a desplegar ese servicio y ejecuta:

```powershell
railway ssh --service mantenimiento python -m ops.update
```

La orden verifica la integridad del código, guarda un respaldo cifrado de ambas bases, lo prueba restaurando en bases temporales aisladas, y después aplica las migraciones aditivas y roles. Si no puede verificar el respaldo, no migra. Los propietarios PostgreSQL se usan solo en mantenimiento. Ni esta orden ni los healthchecks envían mensajes o escriben Odoo.

3. Con las migraciones correctas, despliega el mismo commit en `comercial`, `personal`, `personal-admin`, `webhooks`, `procesos`, `correo`, `odoo-personal`, `revision-horas`. Si se alcanza un fallo crítico, detén activaciones y conserva diagnósticos; no cambies claves para forzar el arranque.
4. Comprueba Healthcheck y logs de cada servicio. Esto comprueba proceso/base, **no acredita Odoo, Meta o Gmail**. Personal verifica su propia base; el comercial puede informar estado sin que una integración externa funcione.
5. En comercial y personal-admin, verifica desde fuera de oficina que el borde devuelve bloqueo incluso añadiendo X-Real-IP falsificado. Desde la oficina debe alcanzar el cierre de aplicación 503. Solo entonces cambia EDGE_IP_RULES_CONFIRMED=true en esos dos servicios y redespliega. Si no se puede comprobar, mantener cerrados.
6. Entra por HTTPS a comercial `/login`: usuario/contraseña conservados. Una instalación nueva tiene BOOTSTRAP_ADMIN_USER=armando y PANEL_PASSWORD en el archivo privado. Completa el alta MFA con un autenticador y guarda los códigos de recuperación. Abre `/v3` para administración y comprobaciones privadas. `/` conserva conversaciones/campañas.
7. Personal-admin reutiliza el administrador laboral existente. Si **no existe ninguno**, ejecuta en mantenimiento:

```powershell
railway ssh --service mantenimiento python -m ops.bootstrap_hr
```

No sustituye contraseñas existentes ni crea un empleado ficticio. Si creó uno, muestra su ID técnico: establece HR_GLOBAL_ADMIN_ID con ese ID en personal-admin y mantén HR_ADMIN_COMPANY_IDS con los ocho IDs. Su contraseña inicial está en HR_BOOTSTRAP_PASSWORD del archivo privado. Después de alta MFA, comprueba el alcance. Si ya hay administrador, conserva su ID/global scope previo; no crees otro por nombre.
8. Revisa las ocho empresas y los historiales. No amplíes roles de otros usuarios para corregir un error de acceso. Verifica las conexiones como indica CONFIGURAR_CONEXIONES.md y ejecuta el manual de aceptación.
9. Después de comprobar volumen/espacio y custodia de BACKUP_KEY, autoriza AUTOMATIC_BACKUP_AUTHORIZED=true en mantenimiento para copia cifrada diaria de ambas bases. Mantén también backups nativos de volúmenes y una copia externa protegida. Los respaldos diarios no se borran automáticamente; configura revisión de espacio/retención y alertas.
10. Retira MIGRATION_AUTHORIZED tras la migración. Conserva claves de recuperación fuera de Railway. No reanudes bots/lectores antiguos y nuevos a la vez. El PC puede apagarse cuando la migración y el corte a Railway estén aceptados; hasta entonces conserva el origen.

## 7. Presupuesto y funcionamiento permanente

No se ejecuta Ollama ni navegador en producción. La IA usa Gemini API autorizada; gran parte del filtrado, colas, datos, informes y respuestas verificables es determinista. Las llamadas/tokens/costes estimados tienen límites y caché. Los topes por empresa no son un tope global de facturación del proveedor: configura además límites y alertas en Google y Railway.

Configura alertas de gasto y recursos desde el primer día. Mide consumo real antes de fijar memoria mínima: el worker usa Python y Node y puede necesitar más que un portal web. Nunca uses sleep para ahorrar en un lector que deba recibir continuamente. Puedes mantener integraciones no utilizadas funcionalmente apagadas, o suspender su servicio específico si no almacena recepción necesaria. No suspendas PostgreSQL ni mantenimiento si dependes de sus copias. No se garantiza una factura final ni un SLA de autonomía con solo una compilación correcta.

Fuentes oficiales de los pasos CLI y plataforma: https://docs.railway.com/cli/volume · https://docs.railway.com/cli/ssh · https://docs.railway.com/cli/variable · https://docs.railway.com/volumes/backups · https://docs.railway.com/deployments/healthchecks · https://docs.railway.com/networking/edge-rules
