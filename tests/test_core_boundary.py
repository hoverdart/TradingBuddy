import os
import shutil
import subprocess
import sys
from pathlib import Path


def test_core_imports_without_tradingbuddy(tmp_path):
    shutil.copytree(Path("src/buddycore"), tmp_path / "buddycore")
    script = """
import importlib.abc, pkgutil, sys
class BlockTradingBuddy(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "tradingbuddy" or fullname.startswith("tradingbuddy."):
            raise ImportError("tradingbuddy absent")
sys.meta_path.insert(0, BlockTradingBuddy())
import buddycore
for module in pkgutil.walk_packages(buddycore.__path__, buddycore.__name__ + "."):
    __import__(module.name)
"""
    env = {**os.environ, "PYTHONPATH": str(tmp_path)}
    subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=env, check=True)
