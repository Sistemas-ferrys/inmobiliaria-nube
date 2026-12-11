from unittest.mock import patch
from cloud import telegram_pilot as p
from cloud import telegram_search as search
from cloud.conversation_core import factual_price,ensure_offer
import pytest

def ctx(ref='REF-10',**values):
    return {'company_id':24,'allowed':True,'property':{'ofertable':True,'values':{'referencia':ref,'operacion':'alquiler','precio_alquiler':850,**values}}}

def test_explicit_and_implicit_price_bypass_search(tmp_path):
    journal=p.Journal(tmp_path/'j.sqlite')
    with patch.object(p,'readonly_context',return_value=ctx()),patch.object(search,'catalog') as catalog:
        answer,_=p.compose_reply(journal,object(),24,100,1,'¿Cuánto cuesta REF-10?')
        assert '850 €' in answer and journal.get('ref')=='REF-10'
        answer,_=p.compose_reply(journal,object(),24,100,2,'¿Cuánto cuesta?')
        assert '850 €' in answer
        catalog.assert_not_called()

def test_missing_zero_price_and_historical_conflict(tmp_path):
    assert 'No tengo el precio' in factual_price(ctx(precio_alquiler=0),'precio')
    with pytest.raises(ValueError):ensure_offer(ctx('BOCANEGRA'),'BOCANEGRA')
    journal=p.Journal(tmp_path/'j.sqlite')
    with patch.object(p,'readonly_context',return_value=ctx('BOCANEGRA')):
        answer,_=p.compose_reply(journal,object(),24,100,1,'¿Cuánto cuesta BOCANEGRA?')
        assert 'revisión' in answer and '850' not in answer

def test_unavailable_is_semantic_and_does_not_offer(tmp_path):
    journal=p.Journal(tmp_path/'j.sqlite')
    with patch.object(search,'catalog') as catalog:
        answer,_=p.compose_reply(journal,object(),24,100,1,'¿Tenéis alguna ya alquilada?')
        assert 'no se ofrecen' in answer
        catalog.assert_not_called()

def test_verified_values_replace_stale_catalog_and_recheck_filters(tmp_path):
    journal=p.Journal(tmp_path/'j.sqlite')
    record={'referencia':'REF-10','precio_alquiler':500,'operacion':'alquiler'}
    with patch.object(search,'catalog',return_value={'records':[record]}),patch.object(p,'readonly_context',return_value=ctx(precio_alquiler=1200)):
        answer,_=p.compose_reply(journal,object(),24,100,1,'Busco alquiler hasta 900 euros')
        assert 'REF-10' not in answer
        assert 'confirmar' in answer

def test_human_saved_and_no_external_transfer_claim(tmp_path):
    journal=p.Journal(tmp_path/'j.sqlite')
    answer,_=p.compose_reply(journal,object(),24,100,1,'Quiero hablar con un comercial')
    assert 'pending' in journal.get('handoff:24:100')
    assert 'no puede transferir' in answer

def test_location_change_preserves_operation_and_bedrooms(tmp_path):
    journal=p.Journal(tmp_path/'j.sqlite')
    journal.set('search_preferences','{"operacion":"alquiler","dormitorios_min":2,"lugar":"Rota"}')
    with patch.object(search,'catalog',return_value={'records':[]}) as catalog:
        p.compose_reply(journal,object(),24,100,1,'Alquiler en Jerez')
        criteria=catalog.call_args.args[1]
        assert criteria['lugar']=='Jerez' and criteria['operacion']=='alquiler' and criteria['dormitorios_min']==2
