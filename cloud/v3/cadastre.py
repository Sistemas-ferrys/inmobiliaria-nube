"""Public geometry only. No protected ownership or legal-boundary claims."""
import json,math,re
from datetime import datetime,timezone
from urllib.parse import urlencode
from defusedxml import ElementTree as ET
HOST='ovc.catastro.meh.es'
def perimeter(points):
 if not isinstance(points,list) or not 4<=len(points)<=20000 or points[0]!=points[-1]:raise ValueError('Anillo cerrado de 4 a 20000 puntos requerido')
 total=0.0;radius=6371008.8
 for a,b in zip(points,points[1:]):
  if len(a)!=2 or len(b)!=2:raise ValueError('Coordenadas inválidas')
  lon1,lat1,lon2,lat2=map(float,(*a,*b))
  if not all(map(math.isfinite,(lon1,lat1,lon2,lat2))) or not(-180<=lon1<=180 and -180<=lon2<=180 and -90<=lat1<=90 and -90<=lat2<=90):raise ValueError('Coordenada fuera de rango')
  a1,a2=map(math.radians,(lat1,lat2));delta=math.radians(lat2-lat1);dlon=math.radians(lon2-lon1)
  h=math.sin(delta/2)**2+math.cos(a1)*math.cos(a2)*math.sin(dlon/2)**2
  total+=2*radius*math.asin(min(1,math.sqrt(h)))
 return round(total,2)
def parse(raw,reference,url):
 if len(raw)>2_000_000 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('XML no permitido o excesivo')
 root=ET.fromstring(raw,forbid_dtd=True);parcels=[x for x in root.iter() if x.tag.split('}')[-1]=='CadastralParcel']
 if len(parcels)!=1:raise ValueError('Parcela no identificada de forma única')
 parcel=parcels[0];ids=[(x.text or '').strip() for x in parcel.iter() if x.tag.split('}')[-1]=='nationalCadastralReference']
 if reference[:14] not in ids:raise ValueError('La geometría no coincide con la referencia')
 rings=[]
 for polygon in [x for x in parcel.iter() if x.tag.split('}')[-1] in ('Polygon','PolygonPatch')]:
  srs=polygon.attrib.get('srsName') or next((x.attrib.get('srsName') for x in parcel.iter() if x.attrib.get('srsName')),None)
  if not srs or not(re.search(r'(?:EPSG(?::|::|/0/))(?:4258|4326)$',srs,re.I)):raise ValueError('CRS sin verificar; no se adivinan coordenadas proyectadas')
  for exterior in [x for x in polygon.iter() if x.tag.split('}')[-1]=='exterior']:
   lists=[x for x in exterior.iter() if x.tag.split('}')[-1]=='posList']
   if len(lists)!=1:raise ValueError('Formato geométrico no compatible')
   node=lists[0]
   if node.attrib.get('srsDimension','2')!='2':raise ValueError('Geometría no bidimensional')
   nums=list(map(float,(node.text or '').split()))
   if len(nums)%2:raise ValueError('Número de coordenadas inválido')
   # WFS EPSG:4326/4258 follows the latitude, longitude axis order.
   points=[[nums[i+1],nums[i]] for i in range(0,len(nums),2)];rings.append(points)
 if not rings:raise ValueError('No hay perímetro verificable en la respuesta')
 areas=[x.text for x in parcel.iter() if x.tag.split('}')[-1]=='areaValue']
 point=rings[0][0]
 return {'reference':reference,'rings':rings,'perimeter_m':round(sum(perimeter(r) for r in rings),2),'area_m2_reported':areas[0] if areas else None,'method':'haversine sphere R=6371008.8m; approximate exterior perimeter, holes excluded','confidence':'source_geometry_verified_metric_approximate','source':url,'queried_at':datetime.now(timezone.utc).isoformat(),'google_maps':'https://www.google.com/maps/search/?'+urlencode({'api':1,'query':str(point[1])+','+str(point[0])}),'legal_boundary':False,'discrepancies':[]}
def lookup(reference):
 from ..safe_http import request_bytes
 from ..deployment import external_allowed
 external_allowed('consulta pública Catastro')
 if not re.fullmatch(r'[A-Z0-9]{14}(?:[A-Z0-9]{6})?',str(reference)):raise ValueError('Referencia catastral inválida')
 query={'service':'WFS','version':'2.0.0','request':'GetFeature','STOREDQUERIE_ID':'GetParcel','refcat':reference[:14],'srsname':'urn:ogc:def:crs:EPSG::4326'}
 url='https://'+HOST+'/INSPIRE/wfsCP.aspx?'+urlencode(query)
 result=request_bytes(url,hosts={HOST},max_bytes=2_000_000)
 if result.status!=200:raise ValueError('Catastro no ha confirmado la consulta')
 return parse(result.body,reference,url)

def contains(ring,lon,lat):
 inside=False
 for a,b in zip(ring,ring[1:]):
  if (a[1]>lat)!=(b[1]>lat) and lon<(b[0]-a[0])*(lat-a[1])/(b[1]-a[1])+a[0]:inside=not inside
 return inside

def lookup_coordinates(latitude,longitude):
 from ..safe_http import request_bytes
 from ..deployment import external_allowed
 external_allowed('consulta catastral por coordenadas')
 lat,lon=float(latitude),float(longitude)
 if not math.isfinite(lat) or not math.isfinite(lon) or not(27<=lat<=44 and -19<=lon<=5):raise ValueError('Coordenadas fuera del ámbito catastral español soportado')
 # Tiny WGS84 query around the supplied point. WFS 2 follows latitude/longitude.
 delta=0.00002;srs='urn:ogc:def:crs:EPSG::4326'
 query={'service':'WFS','version':'2.0.0','request':'GetFeature','typenames':'cp:CadastralParcel','srsname':srs,'bbox':','.join(map(str,(lat-delta,lon-delta,lat+delta,lon+delta)))+','+srs}
 url='https://'+HOST+'/INSPIRE/wfsCP.aspx?'+urlencode(query);result=request_bytes(url,hosts={HOST},max_bytes=2_000_000)
 if result.status!=200 or b'<!DOCTYPE' in result.body.upper() or b'<!ENTITY' in result.body.upper():raise ValueError('Respuesta catastral no verificable')
 root=ET.fromstring(result.body,forbid_dtd=True);parcels=[x for x in root.iter() if x.tag.split('}')[-1]=='CadastralParcel']
 if len(parcels)>30:raise ValueError('Demasiadas parcelas; concreta la referencia catastral')
 matches=[]
 for parcel in parcels:
  ids=[(x.text or '').strip() for x in parcel.iter() if x.tag.split('}')[-1]=='nationalCadastralReference']
  if len(ids)!=1 or any(x.tag.split('}')[-1]=='interior' for x in parcel.iter()):continue
  try:value=parse(ET.tostring(parcel),ids[0],url)
  except ValueError:continue
  if any(contains(r,lon,lat) for r in value['rings']):matches.append(value)
 if len(matches)!=1:raise ValueError('La coordenada no identifica una única parcela verificable; aporta referencia')
 return {**matches[0],'input_coordinates':{'latitude':lat,'longitude':lon}}

def analyse_input(data):
 if data.get('reference'):return lookup(str(data['reference']).strip().upper())
 if data.get('latitude') not in (None,'') and data.get('longitude') not in (None,''):return lookup_coordinates(data['latitude'],data['longitude'])
 text=str(data.get('query','')).strip()[:2000]
 if not text:raise ValueError('Indica referencia, coordenadas, dirección o enlace')
 # A listing reference is not a cadastral reference. Do not infer the latter.
 return {'state':'pending_validation','input':text,'additional_information':str(data.get('additional_information',''))[:3000],'reason':'Se necesita referencia catastral o coordenadas verificadas. La dirección/enlace se conserva para revisión sin inventar geometría.','source':'user_supplied_not_geocoded','queried_at':datetime.now(timezone.utc).isoformat(),'google_maps':'https://www.google.com/maps/search/?'+urlencode({'api':1,'query':text}) if not text.startswith('https://') else None,'legal_boundary':False,'confidence':'unverified','perimeter_m':None}
