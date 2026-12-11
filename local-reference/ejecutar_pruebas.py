"""Run Python and Node tests with the same explicit Python interpreter."""
import os
from pathlib import Path
import subprocess
import sys
from node_runtime import find_node

ROOT=Path(__file__).resolve().parent


def main():
    env={**os.environ,'BOT_PYTHON':sys.executable,'PYTHONIOENCODING':'utf-8'}
    print('[1/2] Pruebas Python...',flush=True)
    result=subprocess.run([sys.executable,'-m','unittest','discover','-s','PRUEBAS','-v'],cwd=ROOT,env=env)
    if result.returncode: return result.returncode
    node=find_node(ROOT)
    if not node:
        print('Falta Node.js para completar la comprobación. Colócalo en Preparar_PC o instálalo. No se da la prueba por completada.',flush=True)
        return 1
    print('[2/2] Pruebas Node con el mismo Python...',flush=True)
    files=[str(p) for p in sorted((ROOT/'PRUEBAS').glob('*.mjs'))]
    if not files:
        print('Faltan los archivos de pruebas Node.',flush=True);return 1
    result=subprocess.run([node,'--test',*files],cwd=ROOT,env=env)
    if result.returncode: return result.returncode
    print('Pruebas Python y Node OK. Sin conexiones externas ni envíos.',flush=True)
    return 0


if __name__=='__main__': sys.exit(main())
