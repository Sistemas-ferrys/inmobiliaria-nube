# Odoo server action. No imports: datetime is supplied by safe_eval.
now = datetime.datetime.utcnow()
for lead in records:
    lost = not lead.active and lead.probability == 0
    if lost and not lead.x_bot_lost_since:
        lead.write({'x_bot_lost_since': now, 'x_bot_retention_issue': False})
    elif not lost and lead.x_bot_lost_since:
        values = {'x_bot_lost_since': False, 'x_bot_retention_issue': False}
        if lead.x_bot_result == 'Fracaso':
            values['x_bot_result'] = 'A la espera de respuesta'
        lead.write(values)
