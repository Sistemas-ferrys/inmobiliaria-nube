from unittest.mock import patch
from cloud import telegram_public as bot
from cloud.telegram_pilot import Journal


def test_public_only_private_and_per_chat_isolated(tmp_path):
    journal = Journal(tmp_path / 'test.sqlite')
    def update(uid, chat, kind='private', text='hola'):
        return {'update_id': uid, 'message': {'message_id': uid,
                'chat': {'id': chat, 'type': kind},
                'from': {'id': chat, 'is_bot': False}, 'text': text}}
    with patch.object(bot, 'compose_reply', return_value=('respuesta', False)) as reply, \
         patch.object(bot, 'send_once') as send:
        bot.handle_update(journal, object(), update(1, 11), 28)
        bot.handle_update(journal, object(), update(2, 22), 28)
        bot.handle_update(journal, object(), update(3, 33, 'group'), 28)
        assert reply.call_count == 2
        assert reply.call_args_list[0].args[0].prefix == 'chat:11:'
        assert reply.call_args_list[1].args[0].prefix == 'chat:22:'
        assert send.call_count == 2


def test_limit_per_customer_and_no_flood(tmp_path):
    journal = Journal(tmp_path / 'test.sqlite')
    assert [bot.admission(journal, 11, now=7200) for _ in range(14)] == (['allow'] * 12 + ['notify', 'silent'])
    assert bot.admission(journal, 22, now=7200) == 'allow'
    assert bot.admission(journal, 11, now=10800) == 'allow'


def test_remove_chat_state(tmp_path):
    journal = Journal(tmp_path / 'test.sqlite')
    journal.set('chat:11:search_preferences', '{"localidad":"Jerez"}')
    journal.set('chat:22:search_preferences', '{"localidad":"Cádiz"}')
    journal.start(1, 11, 1)
    bot.erase_chat(journal, 11)
    assert journal.get('chat:11:search_preferences') is None
    assert journal.get('chat:22:search_preferences') is not None
    assert journal.db.execute('SELECT count(*) AS n FROM messages WHERE chat_id=11').fetchone()['n'] == 0
