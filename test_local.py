"""Prefer host pytest. This PC can also load only the bundled pure Python test packages, read-only."""
import sys,os,tempfile
from pathlib import Path
os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
sys.dont_write_bytecode=True
from edem_mcp.core import PY
try:import pytest
except ImportError:
    # Restrict fallback to pure-Python testing dependencies. Never import cp38 native modules.
    import importlib.abc,importlib.machinery
    class Pure(importlib.abc.MetaPathFinder):
        def find_spec(self,fullname,path=None,target=None):
            if path is None and fullname in 'pytest _pytest py pluggy iniconfig tomli packaging pyparsing atomicwrites more_itertools'.split():
                return importlib.machinery.PathFinder.find_spec(fullname,[str(PY.parent/'Lib/site-packages')])
    sys.meta_path.append(Pure())
    import pytest
print('pytest',pytest.__version__,flush=True)
raise SystemExit(pytest.main(['tests','--basetemp='+str(Path.cwd()/('.pytest-'+os.urandom(8).hex())),'-q','-p','no:cacheprovider','--assert=plain']))


