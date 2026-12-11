"""Extra write gate for new V3 Odoo mutations; reception/local persistence remain independent."""
import os
from ..deployment import external_allowed

def odoo_write_allowed():
 external_allowed('escritura nueva V3 en Odoo')
 if os.getenv('EXTERNAL_WRITES_ENABLED','false')!='true':raise PermissionError('Escrituras Odoo V3 desactivadas por el técnico')
