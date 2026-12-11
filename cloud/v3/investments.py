"""Private deterministic scenario calculator; never an automatic investment decision."""
from datetime import date
from decimal import Decimal,InvalidOperation
import math
TYPES={'OKU':('legal','possession','maintenance'),'CDR':('assignment','legal','charges','maintenance'),'NPL':('legal','servicing','charges'),'REO':('renovation','maintenance','marketing')}
COMMON=('taxes','notary_registry','financing','other')
def money(value):
 if isinstance(value,bool):raise ValueError('Importe inválido')
 try:n=Decimal(str(value))
 except InvalidOperation:raise ValueError('Importe inválido') from None
 if not n.is_finite() or n<0 or n>Decimal('1000000000000'):raise ValueError('Importe fuera de rango')
 return n.quantize(Decimal('0.01'))

def xirr(flows):
 if not isinstance(flows,list) or len(flows)<2:return None
 items=sorted((date.fromisoformat(x['date']),Decimal(str(x['amount']))) for x in flows)
 if any(not amount.is_finite() for _,amount in items):raise ValueError('Flujo no finito')
 nonzero=[a for _,a in items if a]
 if not nonzero or nonzero[0]>=0 or not any(a>0 for a in nonzero):return None
 if sum((a<0)!=(b<0) for a,b in zip(nonzero,nonzero[1:]))!=1:return None
 origin=items[0][0]
 def npv_log(lograte):return sum(float(amount)*math.exp(-lograte*(day-origin).days/365) for day,amount in items)
 lo,hi=-13.8,13.8
 if npv_log(lo)*npv_log(hi)>0:return None
 for _ in range(150):
  mid=(lo+hi)/2
  if npv_log(mid)>0:lo=mid
  else:hi=mid
 return math.expm1((lo+hi)/2)*100

def analyse(payload):
 kind=payload.get('type');scenarios=payload.get('scenarios')
 if kind not in TYPES or not isinstance(scenarios,dict):raise ValueError('Tipo o escenarios no válidos')
 output={};required=COMMON+TYPES[kind]
 for label in ('conservative','base','optimistic'):
  row=scenarios.get(label,{})
  if not isinstance(row,dict):raise ValueError('Escenario inválido')
  missing=[k for k in ('acquisition','market_value','net_exit','months') if row.get(k) is None]
  costs=row.get('costs',{})
  if not isinstance(costs,dict):raise ValueError('Costes inválidos')
  missing += ['costs.'+k for k in required if costs.get(k) is None]
  if missing:output[label]={'state':'pending_validation','missing':missing};continue
  purchase=money(row['acquisition']);market=money(row['market_value']);exit_value=money(row['net_exit']);months=float(row['months'])
  if not math.isfinite(months) or not 1<=months<=1200:raise ValueError('Plazo inválido')
  total_cost=sum((money(value) for value in costs.values()),Decimal(0));investment=purchase+total_cost
  if investment<=0:raise ValueError('Inversión total debe ser positiva')
  profit=exit_value-investment;roi=profit/investment*100
  annual=(math.pow(float(exit_value/investment),12/months)-1)*100
  evidence=row.get('evidence',[]);verified=bool(row.get('verified') is True and isinstance(evidence,list) and evidence and all(isinstance(e,str) and 5<=len(e)<=1000 for e in evidence))
  result={'state':'calculated' if verified else 'pending_validation','acquisition':str(purchase),'market_value':str(market),'costs':str(total_cost),'total_investment':str(investment),'net_exit':str(exit_value),'profit':str(profit),'net_return_pct':round(float(roi),6),'annualized_return_pct':round(annual,6),'months':months,'confidence':'documented' if verified else 'unverified','evidence':evidence[:20] if isinstance(evidence,list) else [],'opportunity':False,'irr_pct':xirr(row.get('cashflows')) if row.get('cashflows') else None}
  if label=='base' and verified and roi>Decimal('20'):result['opportunity']=True
  output[label]=result
 return {'type':kind,'scenarios':output,'threshold_net_return_pct':20,'opportunity':bool(output['base'].get('opportunity')),'automatic_decision':False,'notes':'El valor neto de salida debe descontar costes de venta no incluidos antes. No contar dos veces impuestos/comisiones. TIR solo si existe una raíz no ambigua.'}
