"""Registration-time employee/admin boundary. Legacy retained for local recovery."""
import os
PUBLIC={('/health','GET'),('/','GET'),('/<name>','GET'),('/session/login','POST'),('/session/logout','POST'),('/employee/me/summary','GET'),('/employee/attendance','POST'),('/employee/schedule','GET'),('/employee/leaves','GET'),('/employee/leaves','POST'),('/employee/corrections','POST'),('/employee/attendance/batch','POST'),('/employee/export','GET'),('/employee/calendar/people','GET'),('/employee/calendar','GET'),('/employee/calendar/corrections','POST'),('/employee/calendar/plan','GET'),('/employee/calendar/plan','POST'),('/employee/archive','GET'),('/management.js','GET'),('/management.css','GET')}
AUTH={'/health','/','/<name>','/session/login','/session/logout','/management.js','/management.css','/employee/me/summary','/employee/calendar/people','/employee/calendar'}
BLOCKED={'/manager/employee','/manager/schedule','/hr/policy','/hr/close-period'}
def selected(value=None):
 value=value or os.getenv('HR_APP_PROFILE','legacy')
 if value not in ('legacy','employee','admin'):raise ValueError('Perfil de Personal no válido')
 if os.getenv('DEPLOYMENT_ENV')=='railway' and value=='legacy':raise ValueError('Railway exige perfiles de Personal separados')
 return value
class Routes:
 def __init__(self,app,profile):self.app=app;self.profile=profile
 def route(self,rule,**options):
  methods=options.get('methods',['GET'])
  if self.profile=='legacy':return self.app.route(rule,**options)
  if rule in BLOCKED:return lambda fn:fn
  allowed=[m for m in methods if (rule,m) in PUBLIC] if self.profile=='employee' else list(methods) if rule in AUTH or rule.startswith(('/manager/','/accounting/','/admin/')) else []
  return self.app.route(rule,**{**options,'methods':allowed}) if allowed else lambda fn:fn
 def get(self,rule,**kw):return self.route(rule,methods=['GET'],**kw)
 def post(self,rule,**kw):return self.route(rule,methods=['POST'],**kw)
 def __getattr__(self,name):return getattr(self.app,name)
