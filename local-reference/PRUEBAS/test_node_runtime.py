import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from node_runtime import find_node

class PortableNodeTests(unittest.TestCase):
 def test_portable_preferred_numeric_version_and_space_path(self):
  with tempfile.TemporaryDirectory(prefix='Node prueba ') as d:
   for version in ('22.10.0','26.9.0','26.12.0','20.0.0'):
    exe=Path(d)/'Preparar_PC'/('node-v'+version+'-win-x64')/'node.exe'
    exe.parent.mkdir(parents=True);exe.touch()
   with patch('node_runtime.shutil.which',return_value='/installed/node'):
    self.assertIn('26.12.0',find_node(d))
 def test_zip_not_extracted_falls_back(self):
  with tempfile.TemporaryDirectory() as d,patch('node_runtime.shutil.which',return_value='/installed/node'):
   p=Path(d)/'Preparar_PC/node-v26.12.0-win-x64';p.mkdir(parents=True)
   self.assertEqual(find_node(d),'/installed/node')
 def test_missing_node(self):
  with tempfile.TemporaryDirectory() as d,patch('node_runtime.shutil.which',return_value=None):
   self.assertIsNone(find_node(d))
