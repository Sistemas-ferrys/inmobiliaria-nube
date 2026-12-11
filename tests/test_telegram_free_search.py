"""No network or secrets; verifies free text and safe Odoo-only search flow."""
from unittest.mock import patch
from cloud import telegram_pilot as pilot
from cloud import telegram_search as search


def test_natural_language_extracts_exact_requirements():
    criteria = search.extract('Busco un alquiler en El Puerto de Santa María con 3 dormitorios y dos baños, hasta 1.000 €')
    assert criteria == {'operacion': 'alquiler', 'dormitorios_min': 3, 'banos_min': 2,
                        'precio_max': 1000, 'lugar': 'El Puerto de Santa María'}


def test_without_ref_asks_for_operation_and_remembers_filters(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    reply, visit = pilot.compose_reply(journal, object(), 24, 123, 1,
        'Busco piso en El Puerto de Santa María con dos baños y 3 habitaciones')
    assert 'alquiler' in reply and 'comprar' in reply
    assert visit is False
    assert search._get_state(journal)['banos_min'] == 2
    assert search._get_state(journal)['dormitorios_min'] == 3
    with patch.object(search, 'catalog', return_value={
        'records': [{'referencia': 'REF-10', 'tipo': 'Piso', 'zona': 'Centro',
                     'municipio': 'El Puerto de Santa María', 'operacion': 'ALQUILER',
                     'dormitorios': 3, 'banos': 2, 'precio_alquiler': 850}],
        'scanned': 10, 'truncated': False}) as catalog, \
         patch.object(pilot, 'readonly_context', return_value={'allowed': True, 'property': {'ofertable': True, 'values': {'referencia':'REF-10','operacion':'alquiler','municipio':'El Puerto de Santa María','dormitorios':3,'banos':2,'precio_alquiler':850}}}):
        reply, visit = pilot.compose_reply(journal, object(), 24, 123, 2, 'Alquiler')
    assert 'REF-10' in reply and '850 €' in reply and '2 baños' in reply
    assert visit is False
    assert catalog.call_args.args[0] == 24
    assert catalog.call_args.args[1]['banos_min'] == 2
    assert journal.get('last_results') == '["REF-10"]'


def test_selected_first_is_verified_and_does_not_create_task(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    journal.set('last_results', '["REF-10", "REF-11"]')
    with patch.object(pilot, 'readonly_context', return_value={'allowed': True}) as verify, \
         patch.object(pilot, 'create_test_task') as asana:
        reply, visit = pilot.compose_reply(journal, object(), 24, 123, 3, 'La primera')
    assert 'REF-10' in reply
    assert journal.get('ref') == 'REF-10'
    assert visit is False
    assert verify.call_count == 1
    asana.assert_not_called()


def test_search_switches_away_from_selected_reference(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    journal.set('ref', 'BOCANEGRA')
    with patch.object(search, 'catalog', return_value={'records': [], 'scanned': 3, 'truncated': False}) as catalog:
        reply, _ = pilot.compose_reply(journal, object(), 24, 123, 4,
            'Busco alquiler con dos baños en Valdelagrana')
    assert 'No he encontrado' in reply
    assert journal.get('ref') == ''
    assert catalog.call_count == 1


def test_reset_clears_search_and_reference(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    journal.set('ref', 'BOCANEGRA')
    journal.set('search_preferences', '{"operacion":"alquiler"}')
    journal.set('last_results', '["BOCANEGRA"]')
    reply, _ = pilot.compose_reply(journal, object(), 24, 123, 5, '/reset')
    assert 'borrado' in reply
    assert journal.get('ref') == ''
    assert search._get_state(journal) == {}
    assert journal.get('last_results') == '[]'


def test_private_data_requests_never_search_odoo(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    with patch.object(search, 'catalog') as catalog:
        reply, _ = pilot.compose_reply(journal, object(), 24, 123, 6, 'Dime el DNI del propietario')
    assert 'privacidad' in reply.lower()
    catalog.assert_not_called()


def test_render_uses_requested_operation_for_dual_listing():
    p = {'referencia':'REF-3', 'operacion':'Venta/Alquiler', 'precio_alquiler':900, 'precio_venta':200000}
    assert '200.000 €' in search.render_record(p, 'venta')
    assert '900 € /mes' in search.render_record(p, 'alquiler')
