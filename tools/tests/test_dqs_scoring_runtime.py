from pathlib import Path
import shutil
import subprocess

import pytest


def test_common_dqs_calculation_and_native_delegation():
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js is unavailable')
    root = Path(__file__).resolve().parents[2]
    subprocess.run([node, '--test', str(root / 'backend/tests/dqs-scoring.test.mjs')],
                   cwd=root, check=True, timeout=30)
