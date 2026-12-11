"""Verify file handles are released without relying on platform garbage collection."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR'))
from mvp import State
from core import Estado
import send_guard,odoo_outbox

class SQLiteClosureTests(unittest.TestCase):
    def assert_closed(self, connections):
        self.assertTrue(connections)
        for db in connections:
            with self.assertRaises(sqlite3.ProgrammingError): db.execute('SELECT 1')
    def track(self):
        opened=[]
        original=sqlite3.connect
        def connect(*args,**kwargs):
            db=original(*args,**kwargs);opened.append(db);return db
        return opened,connect
    def test_state_commits_rolls_back_and_closes(self):
        with tempfile.TemporaryDirectory() as d:
            opened,connect=self.track()
            with patch('sqlite3.connect',side_effect=connect):
                state=State(Path(d)/'state.sqlite')
                state.claim('one',{'name':'test'})
                with self.assertRaises(RuntimeError):
                    with state.connect() as db:
                        db.execute("UPDATE events SET state='broken' WHERE id='one'")
                        raise RuntimeError('rollback')
                self.assertEqual(state.get('one')['state'],'Preparando')
            self.assert_closed(opened)
    def test_campaign_state_closes(self):
        with tempfile.TemporaryDirectory() as d:
            opened,connect=self.track()
            with patch('sqlite3.connect',side_effect=connect):
                state=Estado(Path(d)/'campaign.sqlite')
                with state.db() as db: db.execute('SELECT count(*) FROM envios').fetchone()
            self.assert_closed(opened)
    def test_claim_success_and_duplicate_close(self):
        with tempfile.TemporaryDirectory() as d,patch('send_guard.DATA_DIR',Path(d)):
            opened,connect=self.track()
            with patch('sqlite3.connect',side_effect=connect):
                send_guard.claim(1,'Test','correo','a@example.test')
                with self.assertRaises(RuntimeError): send_guard.claim(1,'Test','correo','a@example.test')
            self.assert_closed(opened)
    def test_outbox_failure_preserves_event_but_releases_handles(self):
        with tempfile.TemporaryDirectory() as d,patch('odoo_outbox.DATA_DIR',Path(d)),patch('odoo_service.request',side_effect=RuntimeError('offline')):
            opened,connect=self.track()
            with patch('sqlite3.connect',side_effect=connect):
                with self.assertRaises(RuntimeError): odoo_outbox.enqueue('local',{'event':'reply'})
                # Explicit commit before flush preserves queued events despite failure.
                with od_ctx(Path(d)/'odoo_eventos.sqlite3') as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],1)
            self.assert_closed(opened)

from contextlib import contextmanager,closing
@contextmanager
def od_ctx(path):
    with closing(sqlite3.connect(path)) as db, db: yield db
