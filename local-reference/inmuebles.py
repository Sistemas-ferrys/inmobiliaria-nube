"""Catálogo de Odoo. Compatibilidad del comando catalogo de la versión anterior."""
import sys
import mvp
if __name__=='__main__':
    if len(sys.argv)<2 or sys.argv[1]!='catalogo':
        raise SystemExit('Los inmuebles ya se mantienen en Odoo. Usa inmuebles.py catalogo; este adaptador no importa anuncios ni modifica propiedades automáticamente.')
    sys.argv[1]='catalogo';mvp.main()
