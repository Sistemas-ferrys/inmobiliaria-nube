"""Isolated fake environment for HTTP tests, never production configuration."""
import tempfile,os
temporary=tempfile.TemporaryDirectory()
os.environ.update(DATA_DIR=temporary.name,PANEL_PASSWORD='clave-ficticia-larga-para-test',ALLOW_BASIC_AUTH='true',AUTHORIZED_COMPANY_IDS='24',DATABASE_URL='',REQUIRE_POSTGRES='false',COOKIE_SECURE='false')
