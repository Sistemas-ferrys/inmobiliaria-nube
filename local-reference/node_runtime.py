"""Node portable first, installed Node as fallback. Never changes Windows settings."""
from pathlib import Path
import re
import shutil


def find_node(root):
    root=Path(root)
    portable=root/'Preparar_PC'
    candidates=[]
    if portable.is_dir():
        for folder in portable.glob('node-v*-win-x64'):
            match=re.fullmatch(r'node-v(\d+)\.(\d+)\.(\d+)-win-x64',folder.name)
            exe=folder/'node.exe'
            if match and int(match[1])>=22 and exe.is_file():
                candidates.append((tuple(map(int,match.groups())),exe))
    if candidates: return str(max(candidates,key=lambda x:x[0])[1])
    return shutil.which('node')
