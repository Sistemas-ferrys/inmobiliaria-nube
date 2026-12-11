"""Unit tests: all provider calls are mocked; no credentials or network required."""
import os
from pathlib import Path
from unittest.mock import patch
import pytest

from cloud import telegram_pilot as pilot


def test_safe_reference_rejects_private_fields():
    assert pilot.safe_ref('REF-123') == 'REF-123'
    with pytest.raises(ValueError):
        pilot.safe_ref('calle Mayor 23')
    with pytest.raises(ValueError):
        pilot.safe_ref('https://example.com')


def test_only_whitelisted_private_chat(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    with patch.object(pilot, 'compose_reply', return_value=('respuesta', False)) as compose, \
         patch.object(pilot, 'telegram') as telegram:
        for uid, chat_id, kind in [(1, 111, 'private'), (2, 222, 'group'), (3, 222, 'private')]:
            pilot.process_update(journal, object(), {
                'update_id': uid, 'message': {'message_id': uid, 'chat': {'id': chat_id, 'type': kind},
                'from': {'id': chat_id, 'is_bot': False}, 'text': 'Hola'}}, 222, 1)
        assert compose.call_count == 1
        assert telegram.call_count == 1


def test_reference_uses_only_readonly_context(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    with patch.object(pilot, 'readonly_context', return_value={'allowed': True}) as context:
        reply, _ = pilot.compose_reply(journal, object(), 1, 123, 5, '/ref REF-5')
        assert 'REF-5' in reply
        assert journal.get('ref') == 'REF-5'
        assert context.call_count == 1


def test_context_denies_unapproved_property():
    with patch.object(pilot, 'gateway', return_value={'allowed': True, 'property': {'ofertable': False, 'values': {'referencia': 'REF-1'}}}) as gw:
        with pytest.raises(ValueError):
            pilot.readonly_context(1, 123, 5, 'REF-1', 'precio')
        assert gw.call_args.args[0] == 'context'
        assert gw.call_count == 1


def test_asana_disabled_by_default(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    with patch.dict(os.environ, {'TELEGRAM_PILOT_ASANA_WRITES': 'false'}):
        assert pilot.create_test_task(journal, 'REF-1', 1) == 'disabled'
        assert journal.task_state('REF-1') is None


def test_asana_idempotent_and_no_retry_on_uncertain(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    class FailingAsana:
        count = 0
        def call(self, path, data=None):
            if path == '/tasks':
                self.count += 1
                raise TimeoutError('Provider may have created task')
            return {'gid': '123'}
    api = FailingAsana()
    with patch.dict(os.environ, {'TELEGRAM_PILOT_ASANA_WRITES': 'true',
                                 'TELEGRAM_PILOT_ASANA_PROJECT_ID': '101',
                                 'TELEGRAM_PILOT_ASANA_ASSIGNEE_ID': '102'}), \
         patch('cloud.asana_followup.Asana', return_value=api):
        assert pilot.create_test_task(journal, 'REF-1', 1) == 'uncertain'
        assert pilot.create_test_task(journal, 'REF-1', 1) == 'uncertain'
        assert api.count == 1


def test_telegram_send_uncertain_never_auto_retried(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    update = {'update_id': 1, 'message': {'message_id': 1, 'chat': {'id': 222, 'type': 'private'},
             'from': {'id': 222, 'is_bot': False}, 'text': '/start'}}
    with patch.object(pilot, 'telegram', side_effect=TimeoutError('unknown delivery')) as send:
        pilot.process_update(journal, object(), update, 222, 1)
        pilot.process_update(journal, object(), update, 222, 1)
        assert send.call_count == 1
        assert journal.db.execute('SELECT status FROM messages').fetchone()['status'] == 'uncertain'


def test_validation_does_not_enable_global_send(monkeypatch):
    base = {
        'TELEGRAM_PILOT_ENABLE': 'true', 'DEPLOYMENT_ROLE': 'trusted-worker',
        'DEPLOYMENT_ENV': 'local', 'SIMULATION_MODE': 'false',
        'EXTERNAL_ACTIONS_AUTHORIZED': 'true', 'SEND_ENABLED': 'true',
        'CHATBOT_SEND_ENABLED': 'false', 'EXTERNAL_WRITES_ENABLED': 'false',
        'REQUIRE_POSTGRES': 'true', 'APP_SCHEMA_MANAGED': 'true',
        'ENABLE_APPROVED_CAMPAIGNS': 'false', 'ALLOW_UNGUARDED_AI_TEXT': 'false',
        'AI_PROVIDER': 'ollama', 'OLLAMA_ENABLED': 'true',
        'OLLAMA_URL': 'http://host.docker.internal:11434',
        'TELEGRAM_PILOT_CHAT_ID': '123', 'TELEGRAM_PILOT_COMPANY_ID': '1',
    }
    with patch.dict(os.environ, base):
        with pytest.raises(RuntimeError, match='envíos generales'):
            pilot.validate()


def test_visit_uses_guarded_ai_and_single_asana_task(tmp_path):
    journal = pilot.Journal(tmp_path / 'pilot.sqlite')
    journal.set('ref', 'REF-2')
    context = {'allowed': True, 'property': {'ofertable': True, 'values': {'referencia': 'REF-2'}}}
    with patch.object(pilot, 'readonly_context', return_value=context) as odoo, \
         patch('cloud.ai.generate', return_value=({'texto': 'Voy a trasladar la solicitud.', 'motivo': 'Solicita visita'}, {'cached': True})) as ai, \
         patch.object(pilot, 'create_test_task', return_value='done') as asana:
        reply, visit = pilot.compose_reply(journal, object(), 1, 123, 12, 'Quiero visitar el piso')
        assert visit is True
        assert 'tarea de PRUEBA en Asana' in reply
        assert odoo.call_count == ai.call_count == asana.call_count == 1
