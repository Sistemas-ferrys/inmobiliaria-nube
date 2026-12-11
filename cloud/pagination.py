"""Company filtering before limits; stable keyset pagination for busy panels."""
import base64,json

def page(store,table,companies,limit=100,cursor=''):
    if table not in ('assets','threads'):raise ValueError('Tabla de paginación no permitida')
    if type(limit) is not int or not 1<=limit<=500:raise ValueError('Límite entre 1 y 500')
    if companies is not None and not companies:return {'items':[],'next_cursor':None}
    params=[];where=''
    if companies is not None:
        where=' WHERE t.company IN ('+','.join('?' for _ in companies)+')';params=list(companies)
    sort="COALESCE((SELECT MAX(e.created) FROM events e WHERE e.thread=t.id),'')" if table=='threads' else 't.write_date'
    sql='SELECT * FROM (SELECT t.*,'+sort+' AS _sort FROM '+table+' t'+where+') scoped'
    if cursor:
        try:
            if len(cursor)>2000:raise ValueError()
            value=json.loads(base64.urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
            if set(value)!={'table','sort','id'} or value['table']!=table or not all(isinstance(value[k],str) and len(value[k])<=500 for k in ('sort','id')):raise ValueError()
        except Exception:raise ValueError('Cursor no válido') from None
        sql+=' WHERE (_sort<? OR (_sort=? AND id<?))';params.extend([value['sort'],value['sort'],value['id']])
    sql+=' ORDER BY _sort DESC,id DESC LIMIT ?';params.append(limit+1)
    with store.db() as c:rows=[dict(r) for r in c.execute(sql,params)]
    more=len(rows)>limit;rows=rows[:limit];token=None
    if more:
        last=rows[-1];token=base64.urlsafe_b64encode(json.dumps({'table':table,'sort':last['_sort'],'id':last['id']}).encode()).decode().rstrip('=')
    for row in rows:row.pop('_sort',None)
    return {'items':rows,'next_cursor':token}
