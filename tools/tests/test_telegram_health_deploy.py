from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")


@unittest.skipUnless(BASH, "Bash is required for the deployment readiness check")
class TelegramHealthDeploymentTests(unittest.TestCase):
    def run_probe(self, status: int) -> subprocess.CompletedProcess[str]:
        source = (ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
        endpoint = source.index("https://edabalans.ru/api/health/telegram")
        start = source.rindex("if ! curl", 0, endpoint)
        end = source.index('max_configured="$(', endpoint)
        harness = f"""set -Eeuo pipefail
curl() {{
    case "$*" in
        *https://edabalans.ru/api/health/telegram*) return {status} ;;
        *) return 99 ;;
    esac
}}
{source[start:end]}
echo "continued"
"""
        return subprocess.run([BASH, "-s"], input=harness, text=True, capture_output=True)

    def test_ready_telegram_does_not_warn(self):
        result = self.run_probe(0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("continued", result.stdout)
        self.assertNotIn("Warning:", result.stderr)

    def test_telegram_http_error_or_timeout_does_not_rollback(self):
        for status in (22, 28):
            with self.subTest(status=status):
                result = self.run_probe(status)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("continued", result.stdout)
                self.assertIn("Warning: Telegram readiness check failed", result.stderr)
