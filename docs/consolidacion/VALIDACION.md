# Validación ejecutada tras recuperar el entorno

## Resultados actuales

| Comprobación | Resultado | Límite |
|---|---|---|
| Python acumulado | 446 superadas, 51 subpruebas superadas, 8 omitidas | Registro completo en `resultados/python.txt` |
| Interfaz existente | 23 casos JavaScript superados | jsdom; no navegador humano |
| Motor y contratos de integración | 77 casos JavaScript superados | Adaptadores sintéticos |
| Interfaz cloud y campañas sin leads | 4 casos JavaScript superados | 2 de interfaz, 2 de campañas; total JS 104 |
| Migración Personal 008 | PostgreSQL real, esquema anterior, dos aplicaciones, contraseña y fichaje conservados | Incluida en las 446; datos sintéticos |
| Actualización/restauración representativa de la base | Superada con PostgreSQL real y datos sintéticos | Docker y Windows sustituidos; no migración real |
| npm audit | Cero vulnerabilidades conocidas tras actualizar ws | Dependencia de desarrollo; no certificación |
| pip-audit del lock de aplicación | Cero vulnerabilidades conocidas en 28 dependencias analizadas | No analiza imágenes ni el sistema operativo |
| Ruff F821/F822/F823 | Sin hallazgos | No se ha reformateado el proyecto |
| Bandit | 0 altos, 39 medios, 54 bajos | Avisos contextuales pendientes; no es una auditoría limpia |

Las ocho omisiones son cuatro pruebas de Compose, una del manifiesto instalable de
fase 6 y tres de Docker/Windows. **Omitida no significa superada.**
No se suman ejecuciones repetidas de las mismas pruebas para inflar resultados.

Se conservaron el bloqueo comercial de fichas pendientes de revisar y los mapas
estáticos de campos requeridos por el motor. La primera ejecución sobre la copia
recuperada detectó su omisión; se corrigió y la regresión completa se repitió con éxito.

## Clasificación funcional

| Área | Estado |
|---|---|
| Conservación de usuarios, claves sintéticas, ocho empresas, conversaciones, campañas y fichajes | Probada y operativa en instalación representativa aislada; pendiente equipo real |
| Fichajes, descansos, correcciones, horas, PDF/Excel de la base | Probados en entorno aislado; sin jornadas ficticias en registros laborales reales |
| Audiencias, rutas separadas, vista previa, agrupación y cancelación de solicitudes nunca enviadas | Probadas únicamente con HTTP y datos sintéticos; falta operación real |
| Saldos tipados de Odoo | Implementados, pendientes de lectura real autorizada; desactivados por defecto |
| Odoo/Asana/Telegram/correo/chatbot/memoria/campañas | Código conservado, regresión con simulaciones; conexiones reales no verificadas ahora |
| Ollama/Gemini | Adaptadores conservados; no se ha consultado ningún proveedor de IA aquí |
| Captación/Catastro/inversiones/informes externos | Código y pruebas de la base conservados; fuentes y resultados externos pendientes |
| WhatsApp oficial | Bloqueado por Meta/configuración; sin automatización WhatsApp Web |
| Docker/Caddy/puertos/certificados | Pendientes de validación real; arrancar un contenedor no demostraría integración |
| MFA, conciliación de bajas/traslados, despliegue Railway y migración final | No completados |
| Actualizador final de esta revisión | No completado; no aplicar este avance sobre producción |

## Repetición aislada

1. Python 3.12: crear entorno y `python -m pip install -r requirements.dev.txt`.
2. Para PostgreSQL real, instalar `pgserver` y configurar `TEST_POSTGRES_BIN` con
   el directorio de sus binarios. Nunca usar una base empresarial para estas pruebas.
3. `python -m pytest -q -rs tests` desde la raíz.
4. `npm ci --ignore-scripts`, `npm run test:ui`, `npm run test:engine` y
   `node --test tests/phase6/campaign_no_leads.test.mjs tests/cloud_employee_ui.test.mjs`.
5. `npm audit --json`, `pip-audit -r requirements.cloud.lock --format=json`,
   `ruff check --select F821,F822,F823 cloud employee updater`,
   `bandit -r cloud employee updater -f json`.
6. `python release_tools/verificar_avance.py RUTA_DEL_ZIP` para integridad.

Los hallazgos medios de Bandit incluyen SQL construido con listas de parámetros,
analizadores XML y una excepción TLS del diagnóstico local. Deben revisarse; no se
han silenciado globalmente. El SHA-1 de identificación de contenido se etiqueta como
no criptográfico, sin cambiar el identificador de integración ni usarlo en autenticación.

Fuentes técnicas: contrato oficial Odoo 19 en
https://github.com/odoo/odoo/blob/19.0/addons/hr_holidays/models/hr_leave_type.py
 y aviso de dependencia https://github.com/advisories/GHSA-37g9-w4hg-h9qr .

No se afirma certificación ASVS, cumplimiento normativo ni RPO/RTO por estas pruebas.
