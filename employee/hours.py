"""One interval engine for calendar, weekly review and accounting exports."""
from datetime import date,datetime,time,timedelta,timezone
from zoneinfo import ZoneInfo
from .service import iso
UTC=timezone.utc

def merge(spans):
    result=[]
    for start,end in sorted((a,b) for a,b in spans if b>a):
        if result and start<=result[-1][1]:result[-1]=(result[-1][0],max(end,result[-1][1]))
        else:result.append((start,end))
    return result

def subtract(spans,cuts):
    for a,b in merge(cuts):
        remaining=[]
        for x,y in spans:
            if b<=x or a>=y:remaining.append((x,y))
            else:
                if x<a:remaining.append((x,a))
                if b<y:remaining.append((b,y))
        spans=remaining
    return spans

def seconds(spans):return sum((b-a).total_seconds() for a,b in merge(spans))
def clipped(spans,a,b):return [(max(x,a),min(y,b)) for x,y in spans if x<b and y>a]

def civil(day,hour,zone):
    # Reject impossible/ambiguous boundary times rather than silently shift them.
    naive=datetime.combine(day,time())+timedelta(hours=float(hour));value=naive.replace(tzinfo=zone)
    if value.astimezone(UTC).astimezone(zone).replace(tzinfo=None)!=naive or value.utcoffset()!=naive.replace(tzinfo=zone,fold=1).utcoffset():raise ValueError('Horario con hora ambigua o inexistente: revisar')
    return value.astimezone(UTC)

def period_days(start,end):
    start=date.fromisoformat(start);end=date.fromisoformat(end)
    if end<start or (end-start).days>366:raise ValueError('Selecciona un periodo de hasta 367 días')
    return [start+timedelta(days=i) for i in range((end-start).days+1)]

def calculate(profile,intervals,start,end):
    zone=ZoneInfo(profile.get('timezone') or 'Europe/Madrid');schedule=profile.get('work_schedule') or {};days=period_days(start,end);rows=[]
    # Approved exact intervals only. Date-only leave approximations are never used.
    cuts=[];absence=[]
    for leave in profile.get('leave_requests',[]):
        if leave.get('state')=='validate' and leave.get('exact_start') and leave.get('exact_end'):
            span=(iso(leave['exact_start']),iso(leave['exact_end']));cuts.append(span);absence.append((span,leave.get('name','Ausencia aprobada')))
    holidays=[]
    for leave in schedule.get('holidays',[]):
        span=(iso(leave['start']),iso(leave['end']));cuts.append(span);holidays.append(span)
    cuts.extend((iso(r['start']),iso(r['end'])) for r in schedule.get('excluded_intervals',[]))
    exact=bool(schedule.get('verified')) and not schedule.get('flexible')
    rules=schedule.get('rules',[])
    worked=[(iso(r['start_at']),iso(r['end_at'])) for r in intervals if r['end_at']]
    for day in days:
        a=datetime.combine(day,time(),zone).astimezone(UTC);b=datetime.combine(day+timedelta(days=1),time(),zone).astimezone(UTC)
        planned=[];known=exact and (not schedule.get('valid_from') or day>=date.fromisoformat(schedule['valid_from'])) and (not schedule.get('valid_to') or day<=date.fromisoformat(schedule['valid_to']));reason=schedule.get('error') or ('Calendario no verificado' if not known else '')
        try:
            for rule in rules if known else []:
                if rule.get('date_from') and day<date.fromisoformat(rule['date_from']):continue
                if rule.get('date_to') and day>date.fromisoformat(rule['date_to']):continue
                if rule.get('week_type') not in (None,False,''):
                    known=False;reason='Horario alterno pendiente de verificar su paridad';break
                if int(rule['weekday'])!=day.weekday():continue
                if rule.get('day_period')=='lunch':continue
                endhour=float(rule['end']);starthour=float(rule['start'])
                if not 0<=starthour<endhour<=24:raise ValueError('Tramo de horario no válido')
                planned.append((civil(day,starthour,zone),civil(day,endhour,zone)))
        except (ValueError,KeyError,TypeError):known=False;reason='Horario incompleto o cambio de hora sin resolver'
        for leave in profile.get('leave_requests',[]):
            if leave.get('state')=='validate' and (not leave.get('exact_start') or not leave.get('exact_end')) and leave.get('start_at') and leave.get('end_at') and iso(leave['start_at'])<b and iso(leave['end_at'])>a:
                known=False;reason='Ausencia aprobada sin intervalo exacto confirmado'
        planned=merge(planned);expected=seconds(subtract(planned,cuts)) if known else None
        effective=seconds(clipped(worked,a,b));open_rows=[r['id'] for r in intervals if not r['end_at'] and iso(r['start_at'])<b and a<=datetime.now(UTC)]
        # Gaps within the first/last recorded closed intervals are registered pauses,
        # not every non-worked hour of a day.
        actual=merge(clipped(worked,a,b));breaks=max(0,(actual[-1][1]-actual[0][0]).total_seconds()-seconds(actual)) if actual else 0
        rows.append({'date':day.isoformat(),'expected_seconds':expected,'worked_seconds':effective,'difference_seconds':effective-expected if expected is not None else None,'break_seconds':breaks,'incomplete':open_rows,'holiday':bool(clipped(holidays,a,b)),'absences':[name for span,name in absence if clipped([span],a,b)],'calculation_note':reason,'planned':[{'start':x.isoformat(),'end':y.isoformat()} for x,y in planned] if known else [],'intervals':[r for r in intervals if iso(r['start_at'])<b and (not r['end_at'] or iso(r['end_at'])>a)]})
    known=all(r['expected_seconds'] is not None for r in rows)
    return {'days':rows,'timezone':str(zone),'expected_seconds':sum(r['expected_seconds'] for r in rows) if known else None,'worked_seconds':sum(r['worked_seconds'] for r in rows),'difference_seconds':sum(r['difference_seconds'] for r in rows) if known else None,'incomplete_count':len({key for r in rows for key in r['incomplete']}),'break_seconds':sum(r['break_seconds'] for r in rows)}
