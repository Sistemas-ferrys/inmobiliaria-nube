"""Regression of the approved memory patch supplied in the archive."""
def test_approved_dialogue_patch():
    from cloud.v3.search_dialogue import changes,merge,summary,type_matches
    p={}
    for text in ['Estoy buscando una vivienda en El Puerto de Santa María.', 'Tengo un presupuesto de 250.000 euros.', 'Prefiero que tenga tres habitaciones y terraza.']:
        p=merge(p,changes(text,p))
    assert p['precio_max']==250000,p
    assert p['dormitorios_min']==3,p
    assert 'terraza' in p['extras'],p
    assert 'puerto' in p['lugar'].lower(),p
    assert not p.get('operacion'),p
    assert not changes('¿Recuerdas cuáles son mis requisitos?',p)
    p=merge(p,changes('Quiero comprar',p));assert p['operacion']=='venta'
    p=merge(p,changes('Mejor hasta 300.000 euros',p));assert p['precio_max']==300000
    p=merge(p,changes('Prefiero alquilar',p));assert 'precio_max' not in p and p['operacion']=='alquiler'
    a=merge({},changes('Busco un local en Jerez',{}));assert a.get('tipo_preferido')=='local' and 'jerez' in a['lugar'].lower()
    assert 'precio_max' not in a
    assert not type_matches({'tipo':'Solar'},'vivienda')
    assert type_matches({'tipo':'Piso'},'vivienda')
    print('PRUEBAS DE MEMORIA Y CRITERIOS CORRECTAS')
    
    # Verify dialogue decisions with fake persistence and no network calls.
    from cloud.v3 import search_dialogue as dialogue
    from unittest.mock import patch
    from contextlib import contextmanager
    class FakeDB:
        def execute(self,*args):return []
    class FakeStore:
        @contextmanager
        def db(self):yield FakeDB()
    class FakeRuntime:
        s=FakeStore()
        def issue(self,*args):pass
        def factual_digest(self,context):return 'test-digest'
    r=FakeRuntime(); event={'id':'test','created':'2026-12-02T10:00:00Z'}
    a={};b={}; ta={'id':'test-A','company':28};tb={'id':'test-B','company':28}
    with patch.object(dialogue,'catalog',return_value={'records':[]}) as search:
        x=dialogue.turn(r,event,ta,a,'Estoy buscando una vivienda en El Puerto de Santa María.')
        assert 'comprar o alquilar' in x[0] and 'Puerto' in x[0],x
        x=dialogue.turn(r,event,ta,a,'Tengo un presupuesto de 250.000 euros.')
        assert '250.000' in x[0] and 'comprar o alquilar' in x[0],x
        dialogue.turn(r,event,ta,a,'Prefiero que tenga tres habitaciones y terraza.')
        x=dialogue.turn(r,event,ta,a,'¿Recuerdas cuáles son mis requisitos?')
        assert all(v in x[0] for v in ('Puerto','250.000','3 habitaciones','terraza')),x
        assert search.call_count==0
        dialogue.turn(r,event,tb,b,'Busco un local en alquiler en Jerez')
        dialogue.turn(r,event,tb,b,'Hasta 800 euros al mes')
        assert b['search_preferences']['precio_max']==800
        assert a['search_preferences']['precio_max']==250000
        dialogue.turn(r,event,ta,a,'Quiero comprar')
        assert search.call_args.args[1]['precio_max']==250000
        assert search.call_args.args[1]['dormitorios_min']==3
        assert 'terraza' in search.call_args.args[1]['extras']
    print('PRUEBAS DE DIALOGO Y AISLAMIENTO CORRECTAS')
