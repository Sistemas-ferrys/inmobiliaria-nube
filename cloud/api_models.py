"""Official HTTPS APIs only. No tools, remote state or billable automatic retries."""
import json,os,re
PROVIDERS=('gemini','groq','openai','claude')

def request(provider,model,messages,limit):
    from .connections import secret,ProviderError
    from .safe_http import json_request
    from .ai import QuotaPending
    from urllib.error import HTTPError
    if provider not in PROVIDERS:raise ValueError('Proveedor no autorizado')
    if os.getenv('SIMULATION_MODE','true')!='false' or os.getenv('ALLOW_PAID_AI','false')!='true' or os.getenv('EXTERNAL_ACTIONS_AUTHORIZED','false')!='true':raise PermissionError('IA externa pendiente de autorización expresa')
    if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,149}',model):raise ValueError('Modelo inválido')
    if not 1<=int(limit)<=2000:raise ValueError('Límite inválido')
    if provider in ('openai','groq'):
        host='api.openai.com' if provider=='openai' else 'api.groq.com'
        path='/v1/chat/completions' if provider=='openai' else '/openai/v1/chat/completions'
        headers={'Authorization':'Bearer '+secret('OPENAI_API_KEY' if provider=='openai' else 'GROQ_API_KEY')}
        payload={'model':model,**({'store':False} if provider=='openai' else {}),'messages':messages,'max_completion_tokens':limit,'response_format':{'type':'json_object'}}
    elif provider=='claude':
        host='api.anthropic.com';path='/v1/messages';headers={'x-api-key':secret('ANTHROPIC_API_KEY'),'anthropic-version':os.getenv('ANTHROPIC_VERSION','2023-06-01')}
        payload={'model':model,'max_tokens':limit,'system':'\n'.join(m['content'] for m in messages if m['role']=='system'),'messages':[m for m in messages if m['role']!='system']}
    else:
        host='generativelanguage.googleapis.com';path='/v1beta/models/'+model+':generateContent';headers={'x-goog-api-key':secret('GEMINI_API_KEY')}
        payload={'systemInstruction':{'parts':[{'text':'\n'.join(m['content'] for m in messages if m['role']=='system')}]},'contents':[{'role':'model' if m['role']=='assistant' else 'user','parts':[{'text':m['content']}]} for m in messages if m['role']!='system'],'generationConfig':{'responseMimeType':'application/json','maxOutputTokens':limit}}
    try:result=json_request('https://'+host+path,data=payload,headers=headers,hosts={host})
    except HTTPError as e:
        if e.code==429:raise QuotaPending('Cuota del proveedor agotada') from None
        raise ProviderError(e.code) from None
    if provider in ('groq','openai'):
        if result['choices'][0].get('finish_reason')!='stop':raise ValueError('Respuesta incompleta o rechazada')
        text=result['choices'][0]['message']['content'];usage=result.get('usage',{})
    elif provider=='claude':
        if result.get('stop_reason')!='end_turn':raise ValueError('Respuesta incompleta o rechazada')
        text=''.join(x['text'] for x in result.get('content',[]) if x.get('type')=='text');u=result.get('usage',{});usage={'prompt_tokens':u.get('input_tokens',0),'completion_tokens':u.get('output_tokens',0)}
    else:
        if result['candidates'][0].get('finishReason')!='STOP':raise ValueError('Respuesta incompleta o rechazada')
        text=''.join(x.get('text','') for x in result['candidates'][0]['content']['parts'] if not x.get('thought'));u=result.get('usageMetadata',{});usage={'prompt_tokens':u.get('promptTokenCount',0),'completion_tokens':u.get('candidatesTokenCount',0)+u.get('thoughtsTokenCount',0)}
    if len(text)>64000:raise ValueError('Respuesta excesiva')
    data=json.loads(text)
    if not isinstance(data,dict):raise ValueError('Se requiere objeto JSON')
    return data,usage
