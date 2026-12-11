import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import ejecutar_pruebas as runner

class RunnerTests(unittest.TestCase):
 def test_both_suites_use_current_python_even_with_stale_env(self):
  with tempfile.TemporaryDirectory(prefix='Ruta con espacios ') as d:
   root=Path(d);(root/'PRUEBAS').mkdir();(root/'PRUEBAS'/'example.mjs').touch()
   with patch.object(runner,'ROOT',root),patch.object(runner,'find_node',return_value='C:/Node portable/node.exe'),patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run,patch.dict(os.environ,{'BOT_PYTHON':'otro-python'}):
    self.assertEqual(runner.main(),0)
   calls=run.call_args_list
   self.assertEqual(len(calls),2)
   self.assertEqual(calls[0].args[0][0],sys.executable)
   for call in calls:self.assertEqual(call.kwargs['env']['BOT_PYTHON'],sys.executable)
   self.assertEqual(calls[1].args[0],['C:/Node portable/node.exe','--test',str(root/'PRUEBAS/example.mjs')])
 def test_python_failure_does_not_run_node(self):
  with patch.object(runner.subprocess,'run',return_value=SimpleNamespace(returncode=1)) as run:
   self.assertEqual(runner.main(),1);self.assertEqual(run.call_count,1)
 def test_node_failure_propagates(self):
  with patch.object(runner,'find_node',return_value='node'),patch.object(runner.subprocess,'run',side_effect=[SimpleNamespace(returncode=0),SimpleNamespace(returncode=1)]):
   self.assertEqual(runner.main(),1)
