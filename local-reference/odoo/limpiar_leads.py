# Daily cron on crm.lead. Retention measured from loss, never from creation/write_date.
now = datetime.datetime.utcnow()
cutoff = now - datetime.timedelta(days=30)
Lead = env['crm.lead'].with_context(active_test=False, allowed_company_ids=env.user.company_ids.ids)
# Historical losses without a trustworthy timestamp start their clock now.
missing = Lead.search([('active', '=', False), ('probability', '=', 0), ('x_bot_lost_since', '=', False)], limit=100)
missing.write({'x_bot_lost_since': now})
restored = Lead.search([('x_bot_lost_since', '!=', False), '|', ('active', '=', True), ('probability', '!=', 0)], limit=100)
restored.write({'x_bot_lost_since': False, 'x_bot_retention_issue': False})
params = env['ir.config_parameter']
cursor_key = 'chatbot.retention.leads.%s' % env.uid
cursor = int(params.get_param(cursor_key, '0'))
expired = [('active', '=', False), ('probability', '=', 0), ('x_bot_lost_since', '<=', cutoff)]
leads = Lead.search(expired + [('id', '>', cursor)], limit=100, order='id')
if not leads and cursor:
    leads = Lead.search(expired, limit=100, order='id')
for lead in leads:
    try:
        with env.cr.savepoint():
            env.cr.execute('SELECT id FROM crm_lead WHERE id = %s FOR UPDATE SKIP LOCKED', [lead.id])
            if not env.cr.fetchone():
                continue
            lead.invalidate_recordset()
            if lead.active or lead.probability != 0 or not lead.x_bot_lost_since or lead.x_bot_lost_since > cutoff:
                continue
            # Pending/uncertain sends or Asana records require reconciliation before deletion.
            pending = env['x_bot_event'].search_count([('x_lead_id', '=', lead.id), '|', ('x_state', 'in', ['Reservado', 'Incierto', 'Registrando']), ('x_error', '!=', False)], limit=1)
            if pending or lead.x_bot_asana_state == 'Creando':
                lead.write({'x_bot_retention_issue': 'Registro o envío pendiente: reconciliar antes de borrar.'})
                continue
            if not lead.partner_id:
                lead.write({'x_bot_retention_issue': 'Falta contacto donde conservar las notas; revisar antes de borrar.'})
                continue
            partner = lead.partner_id
            marker = '[LEAD CONSERVADO %s]' % lead.id
            # Preserve existing human notes as well as chatbot summary/history before unlink.
            if marker not in (partner.comment or ''):
                body = lead.description or ''
                partner.write({'comment': (partner.comment or '') + '<p>' + marker + '</p>' + body})
            # unlink respects normal business dependencies and access rights; never sudo/cascade manually.
            lead.unlink()
    except Exception:
        if lead.exists():
            lead.write({'x_bot_retention_issue': 'No se pudo borrar: revisar permisos o dependencias. Se conserva el registro.'})

if leads:
    params.set_param(cursor_key, leads[-1].id)
