from pathlib import Path
import shutil
import subprocess

import unittest


class DqsScoringRuntimeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is unavailable')
    def test_common_dqs_calculation_and_native_delegation(self):
        root = Path(__file__).resolve().parents[2]
        subprocess.run([shutil.which('node'), '--test', str(root / 'backend/tests/dqs-scoring.test.mjs'),
                        str(root / 'backend/tests/client-dashboard-data.test.mjs')],
                       cwd=root, check=True, timeout=30)
