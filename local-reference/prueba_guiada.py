"""Prepara una prueba real sin enviar mensajes ni crear contactos/tareas."""
import json
from datetime import datetime, timezone
from mvp import ROOT, Gateway, settings, save_json, require

def main():
    cfg=settings();company=require(cfg.get('company_id'),'Ejecuta primero configurar.cmd')
    gateway=Gateway(cfg)
    check=gateway.call('diagnostic',company_id=company)
    if not check.get('ready'):
        print(json.dumps(check,ensure_ascii=False,indent=2))
        raise ValueError('Diagnóstico pendiente: no continuar con envíos')
    print('Prueba con TU teléfono autorizado. Este asistente solo consulta Odoo y prepara un JSON; no envía ni crea registros de prueba.')
    number=input('Teléfono completo con prefijo, ejemplo +34...: ').strip()
    name=input('Nombre para identificar la prueba: ').strip()
    reference=input('Referencia EXACTA de un inmueble con destino comercial disponible: ').strip()
    require(number and name and reference,'Completa teléfono, nombre y referencia')
    now=datetime.now(timezone.utc).isoformat()
    event={'company_id':company,'canal':'whatsapp','canal_respuesta':'whatsapp','id_evento':'prueba-controlada-'+now,'fecha':now,'nombre':'[PRUEBA] '+name,'telefono':number,'referencia':reference,'consulta':'PRUEBA CONTROLADA autorizada del circuito WhatsApp, Odoo y Asana. No es una consulta comercial real.','mensaje_enviado':'','resultado':'Exitoso','motivo_tarea':'Solicita atención humana','resumen':'PRUEBA CONTROLADA de funcionamiento. No es una solicitud comercial real. Verificar registro y tarea para Elena con aviso a Armando.','primer_contacto':True}
    context=gateway.call('context',event=event)
    require(context.get('allowed'),'Ficha o contacto bloqueados: '+str(context.get('reason','Revisar Odoo')))
    profile=context.get('perfil') or {}
    event['mensaje_enviado']=f"Hola, soy {profile.get('nombre','')} de {profile.get('empresa','')}. Este es un mensaje de prueba autorizado para comprobar nuestro sistema de atención. No necesitas realizar ninguna gestión. ¿Puedes confirmar que lo has recibido?"
    path=ROOT/cfg['data_dir']/'prueba-controlada.json';save_json(path,event)
    print('Diagnóstico OK. Prueba preparada en '+str(path))
    print('El modo actual es '+('SIMULACIÓN (sin envíos)' if cfg['dry_run'] else 'PRODUCCIÓN (puede enviar si el operador lo ejecuta)'))
    print('En Claude: lee CLAUDE.md y PRUEBA-REAL.md. Procesa únicamente data/prueba-controlada.json; no revises otros contactos. Primero realiza la reserva en simulación. No confirmes ningún envío hasta comprobarlo en WhatsApp Web.')

if __name__=='__main__':
    try:main()
    except Exception as exc:raise SystemExit(str(exc))
