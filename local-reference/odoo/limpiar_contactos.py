# Immediate server action or daily cron; remove only flagged contacts with no usable channel.
Partner = env['res.partner'].with_context(active_test=False, allowed_company_ids=env.user.company_ids.ids)
domain = [('x_bot_cleanup', '=', True), ('email', '=', False), ('phone', '=', False)]
if 'mobile' in Partner._fields:
    domain.append(('mobile', '=', False))
if env.context.get('active_model') == 'res.partner' and env.context.get('active_ids'):
    domain.append(('id', 'in', env.context.get('active_ids')))
params = env['ir.config_parameter']
cursor_key = 'chatbot.retention.contacts.%s' % env.uid
specific = bool(env.context.get('active_model') == 'res.partner' and env.context.get('active_ids'))
cursor = 0 if specific else int(params.get_param(cursor_key, '0'))
contacts = Partner.search(domain + [('id', '>', cursor)], limit=30, order='id')
if not contacts and cursor:
    contacts = Partner.search(domain, limit=30, order='id')
# Any stored business relation protects the contact, including custom Studio contracts.
# Chatter metadata and property fields are not business documents.
relations = env['ir.model.fields'].search([('relation', '=', 'res.partner'), ('ttype', 'in', ['many2one', 'many2many']), ('store', '=', True)])
for partner in contacts:
    try:
        with env.cr.savepoint():
            env.cr.execute('SELECT id FROM res_partner WHERE id = %s FOR UPDATE SKIP LOCKED', [partner.id])
            if not env.cr.fetchone():
                continue
            partner.invalidate_recordset()
            if not partner.x_bot_cleanup or partner.email or partner.phone or ('mobile' in Partner._fields and partner.mobile):
                continue
            protected = False
            for field in relations:
                model_name = field.model
                if model_name in ['mail.message', 'mail.followers', 'mail.activity', 'mail.notification', 'mail.mail', 'ir.attachment'] or model_name.startswith('ir.'):
                    continue
                if model_name not in env:
                    continue
                Model = env[model_name].with_context(active_test=False, allowed_company_ids=env.user.company_ids.ids)
                if Model._transient or field.name not in Model._fields:
                    continue
                # No sudo: inability to verify a relation means preserve, not assume absent.
                relation_domain = [(field.name, 'in', [partner.id])]
                if model_name == 'res.partner':
                    relation_domain.append(('id', '!=', partner.id))
                if Model.search_count(relation_domain, limit=1):
                    protected = True
                    break
            if protected:
                partner.write({'x_bot_cleanup_issue': 'Conservado por relaciones con otros registros (CRM, facturas, contratos, etc.). Sin campañas.'})
            else:
                partner.unlink()
    except Exception:
        if partner.exists():
            partner.write({'x_bot_cleanup_issue': 'No se pudo verificar o borrar con seguridad. Revisar permisos y dependencias.'})

if contacts and not specific:
    params.set_param(cursor_key, contacts[-1].id)
