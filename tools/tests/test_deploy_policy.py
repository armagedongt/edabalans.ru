from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CLASSIFIER = REPOSITORY_ROOT / "infra" / "deploy" / "classify-deploy-impact"
PUBLIC_SITE_PUBLISHER = REPOSITORY_ROOT / "tools" / "publish_public_site_content.ps1"

POLL = REPOSITORY_ROOT / "infra" / "deploy" / "edabalans-deploy-poll"
# Test the installed verifier itself, including on hosts without Bash.
verifier_source = POLL.read_text(encoding="utf-8").split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
verify_ci = types.ModuleType("verify_ci")
exec(compile(verifier_source, str(POLL), "exec"), verify_ci.__dict__)


class DeployPolicyTests(unittest.TestCase):
    def test_search_exclusion_is_scoped_to_the_compatibility_domain(self) -> None:
        source = (REPOSITORY_ROOT / "infra/caddy/Caddyfile").read_text(encoding="utf-8")
        shared = source.split("{$PUBLIC_DOMAIN}, {$SITE_DOMAIN}", 1)[1].split("www.{$PUBLIC_DOMAIN} {", 1)[0]
        self.assertIn("@compatibility_search host {$PUBLIC_DOMAIN}", shared)
        self.assertIn('header @compatibility_search >X-Robots-Tag "noindex"', shared)
        default_headers = shared.split("\theader {", 1)[1].split("\t}", 1)[0]
        self.assertNotIn("X-Robots-Tag", default_headers)
        www = source.split("www.{$PUBLIC_DOMAIN} {", 1)[1].split("\n}", 1)[0]
        self.assertIn('header >X-Robots-Tag "noindex"', www)
        self.assertIn("redir https://{$PUBLIC_DOMAIN}{uri} 308", www)

    def test_public_site_markdown_is_published_as_utf8_without_bom(self) -> None:
        source = PUBLIC_SITE_PUBLISHER.read_text(encoding="utf-8")

        encoding_setup = source.index("$OutputEncoding = $utf8WithoutBom")
        ssh_pipe = source.index("ssh $HostAlias")
        self.assertLess(encoding_setup, ssh_pipe)
        self.assertIn("[Console]::OutputEncoding = $utf8WithoutBom", source)
        self.assertIn(
            "[IO.File]::WriteAllText($contentPath, $updatedMarkdown, $utf8WithoutBom)",
            source,
        )

    def test_backend_build_context_includes_blog_content(self) -> None:
        dockerignore = (REPOSITORY_ROOT / ".dockerignore").read_text(encoding="utf-8")

        self.assertIn("!content/blog/", dockerignore)
        self.assertIn("!content/blog/**", dockerignore)

    def test_backend_build_context_includes_masterclass_editorial_content(self) -> None:
        dockerignore = (REPOSITORY_ROOT / ".dockerignore").read_text(encoding="utf-8")

        self.assertIn("!content/masterclass/editorial/", dockerignore)
        self.assertIn("!content/masterclass/editorial/**", dockerignore)

    def test_deploy_bootstraps_target_policy_and_refreshes_installed_scripts(self) -> None:
        source = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")

        self.assertIn(
            'git show "${TARGET_SHA}:infra/deploy/classify-deploy-impact"',
            source,
        )
        self.assertIn("| bash -s --", source)
        self.assertIn("python3 tools/module_inventory.py --tracked-only", source)
        self.assertIn("if ! python3 tools/module_inventory.py --tracked-only; then", source)
        self.assertGreaterEqual(
            source.count('git checkout --quiet --force "${PREVIOUS_SHA}"'), 2
        )
        self.assertIn("/usr/local/sbin/edabalans-deploy\n", source)
        self.assertIn("/usr/local/sbin/edabalans-deploy-poll\n", source)

    def test_server_git_fetches_use_reliable_http11_transport(self) -> None:
        for script_name in ("edabalans-deploy", "edabalans-deploy-poll"):
            source = (REPOSITORY_ROOT / "infra" / "deploy" / script_name).read_text(
                encoding="utf-8"
            )
            self.assertIn(
                "git -c http.version=HTTP/1.1 fetch --quiet origin main",
                source,
            )

    @unittest.skipUnless(shutil.which("bash") and shutil.which("flock"), "deployment needs Bash and flock")
    def test_pending_migration_blocks_automatic_release_and_reuses_original_base(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            state = repo / "state"
            scripts = REPOSITORY_ROOT / "infra" / "deploy"
            self.git(repo, "init", "-b", "main")
            self.git(repo, "config", "user.email", "test@example.com")
            self.git(repo, "config", "user.name", "Test")
            self.git(repo, "remote", "add", "origin", ".")
            deployment = repo / "infra" / "deploy"
            deployment.mkdir(parents=True)
            shutil.copyfile(CLASSIFIER, deployment / CLASSIFIER.name)
            backup = repo / "infra" / "scripts" / "backup-postgres.sh"
            backup.parent.mkdir()
            backup.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            backup.chmod(0o700)
            (repo / ".env").write_text("ROBOKASSA_TEST_MODE=false\n", encoding="utf-8")
            previous = self.commit(repo, "previous release")
            migration = repo / "backend" / "migrations" / "versions" / "migration.py"
            migration.parent.mkdir(parents=True)
            migration.write_text("# migration\n", encoding="utf-8")
            target = self.commit(repo, "migration checkout")

            poll = (scripts / "edabalans-deploy-poll").read_text(encoding="utf-8")
            poll = poll.replace('"/opt/edabalans"', f'"{repo}"')
            poll = poll.replace('"/var/lib/edabalans-deploy/migration-pending"', f'"{state / "migration-pending"}"')
            deploy = (scripts / "edabalans-deploy").read_text(encoding="utf-8")
            deploy = deploy.replace('"/opt/edabalans"', f'"{repo}"').replace('"/var/lib/edabalans-deploy"', f'"{state}"')
            deploy = deploy.replace('"/var/lock/edabalans-deploy.lock"', f'"{repo / "deploy.lock"}"')
            deploy = deploy.replace("    /usr/local/sbin/edabalans-telegram-watchdog\nsystemctl", "    true\nsystemctl")
            stand_ins = """
docker() { if [[ "${*}" == 'compose exec -T telegram-bot python '* ]]; then echo no; fi; return 0; }
python3() { :; }
systemctl() { :; }
install() { if [[ "$1" == '-d' ]]; then command install "$@"; fi; }
curl() {
    if [[ "$*" == *'https://edabalans.ru/health'* && "$FAIL_HEALTH" == 1 ]]; then return 35; fi
    if [[ "$*" == *'https://edabalans.ru/apps/masterclass-course.html'* ]]; then
        printf 'HTTP/2 401\\r\\ncache-control: private, no-store\\r\\n'
    elif [[ "$*" == *'--write-out'* ]]; then printf 410; fi
}
"""
            deploy = stand_ins + deploy

            state.mkdir()
            pending_record = f"{previous} {target}\n"
            (state / "last-successful-sha").write_text(previous + "\n", encoding="utf-8")
            environment = {**os.environ, "ALLOW_DATABASE_MIGRATIONS": "1", "FAIL_HEALTH": "1"}
            self.git(repo, "checkout", "--detach", previous)
            stale_baseline = subprocess.run(
                ["bash", "-c", deploy, "test-deploy", target, "a" * 40],
                capture_output=True, text=True, env=environment,
            )
            self.assertEqual(4, stale_baseline.returncode, stale_baseline.stderr)
            self.assertIn("poll must recheck coverage", stale_baseline.stderr)
            self.assertEqual(previous, self.git(repo, "rev-parse", "HEAD").strip())
            self.assertFalse((state / "migration-pending").exists())

            failed = subprocess.run(
                ["bash", "-c", deploy, "test-deploy", target], capture_output=True, text=True, env=environment,
            )
            self.assertEqual(35, failed.returncode, failed.stderr)
            self.assertEqual(target, self.git(repo, "rev-parse", "HEAD").strip())
            self.assertEqual(pending_record, (state / "migration-pending").read_text())
            self.assertEqual(previous, (state / "last-successful-sha").read_text().strip())

            environment["ALLOW_DATABASE_MIGRATIONS"] = "0"
            automatic = subprocess.run(["bash", "-c", poll], capture_output=True, text=True, env=environment)
            self.assertEqual(5, automatic.returncode, automatic.stderr)
            self.assertIn("automatic deployment paused", automatic.stderr)
            manual = subprocess.run(
                ["bash", "-c", deploy, "test-deploy", target], capture_output=True, text=True, env=environment,
            )
            self.assertEqual(5, manual.returncode, manual.stderr)
            self.assertIn("manual recovery is required", manual.stderr)
            environment["ALLOW_DATABASE_MIGRATIONS"] = "1"
            self.git(repo, "checkout", "-B", "main", previous)
            migration.parent.mkdir(parents=True, exist_ok=True)
            migration.write_text("# replacement migration\n", encoding="utf-8")
            self.git(repo, "add", "--", str(migration.relative_to(repo)))
            self.git(repo, "commit", "-m", "rewritten migration history")
            replacement = self.git(repo, "rev-parse", "HEAD").strip()
            rewritten = subprocess.run(
                ["bash", "-c", deploy, "test-deploy", replacement], capture_output=True, text=True, env=environment,
            )
            self.assertEqual(5, rewritten.returncode, rewritten.stderr)
            self.assertIn("must preserve the original and pending migration revisions", rewritten.stderr)

            self.git(repo, "checkout", "-B", "main", target)
            self.git(repo, "rm", "--", str(migration.relative_to(repo)))
            self.git(repo, "commit", "-m", "remove pending migration file")
            unsafe_target = self.git(repo, "rev-parse", "HEAD").strip()
            missing_migration = subprocess.run(
                ["bash", "-c", deploy, "test-deploy", unsafe_target], capture_output=True, text=True, env=environment,
            )
            self.assertEqual(5, missing_migration.returncode, missing_migration.stderr)
            self.assertIn("changes migration files from the pending release", missing_migration.stderr)

            self.git(repo, "reset", "--hard", target)
            environment["FAIL_HEALTH"] = "0"
            resumed = subprocess.run(
                ["bash", "-c", deploy, "test-deploy", target], capture_output=True, text=True, env=environment,
            )
            self.assertEqual(0, resumed.returncode, resumed.stderr)
            self.assertFalse((state / "migration-pending").exists())
            self.assertEqual(target, (state / "last-successful-sha").read_text().strip())

    @unittest.skipUnless(shutil.which("bash") and shutil.which("flock"), "deployment needs Bash and flock")
    def test_installed_poll_survives_first_release_rollback_and_rechecks_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo, state, installed, bin_dir = [root / name for name in ("repo", "state", "installed", "bin")]
            for path in (repo, state, installed, bin_dir):
                path.mkdir()
            self.git(repo, "init", "-b", "main")
            self.git(repo, "config", "user.email", "test@example.com")
            self.git(repo, "config", "user.name", "Test")
            self.git(repo, "remote", "add", "origin", ".")
            (repo / ".env").write_text("ROBOKASSA_TEST_MODE=false\n", encoding="utf-8")
            previous = self.commit(repo, "installed revision predates verifier")
            (state / "last-successful-sha").write_text(previous + "\n", encoding="utf-8")

            deployment = repo / "infra" / "deploy"
            deployment.mkdir(parents=True)
            shutil.copyfile(CLASSIFIER, deployment / CLASSIFIER.name)
            for relative in ("backend/code.py", "telegram-bot/service/code.py"):
                path = repo / relative
                path.parent.mkdir(parents=True)
                path.write_text("# new application code\n", encoding="utf-8")

            # Use the actual installed control scripts and real Git checkouts.
            # External service operations are local stand-ins, including a failure
            # after both new control scripts have already been installed.
            deploy = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
            deploy = deploy.replace('"/opt/edabalans"', f'"{repo}"').replace('"/var/lib/edabalans-deploy"', f'"{state}"')
            deploy = deploy.replace('"/var/lock/edabalans-deploy.lock"', f'"{root / "deploy.lock"}"')
            deploy = deploy.replace("/usr/local/sbin/edabalans-deploy-poll", str(installed / "edabalans-deploy-poll"))
            deploy = deploy.replace("/usr/local/sbin/edabalans-deploy", str(installed / "edabalans-deploy"))
            deploy = deploy.replace("    /usr/local/sbin/edabalans-telegram-watchdog\nsystemctl", "    true\nsystemctl")
            stand_ins = """
if [[ "$#" == 2 ]]; then printf '%s\\n' "$2" > "$ARG_LOG"; fi
docker() { if [[ "${*}" == 'compose exec -T telegram-bot python '* ]]; then echo no; fi; return 0; }
python3() { :; }
systemctl() { if [[ "$*" == 'daemon-reload' && "$FAIL_AFTER_INSTALL" == 1 ]]; then return 67; fi; return 0; }
install() {
    if [[ "$1" == '-d' || "${!#}" == "$INSTALLED_DIR/edabalans-deploy" || "${!#}" == "$INSTALLED_DIR/edabalans-deploy-poll" ]]; then
        command install "$@"
    fi
}
curl() {
    if [[ "$*" == *'https://edabalans.ru/apps/masterclass-course.html'* ]]; then
        printf 'HTTP/2 401\\r\\ncache-control: private, no-store\\r\\n'
    elif [[ "$*" == *'--write-out'* ]]; then printf 410; fi
}
"""
            deploy = "#!/usr/bin/env bash\n" + stand_ins + deploy
            (deployment / "edabalans-deploy").write_text(deploy, encoding="utf-8")
            poll = POLL.read_text(encoding="utf-8")
            poll = poll.replace('"/opt/edabalans"', f'"{repo}"').replace('/var/lib/edabalans-deploy/', str(state) + '/')
            poll = poll.replace('/usr/local/sbin/edabalans-deploy', str(installed / "edabalans-deploy"))
            (deployment / "edabalans-deploy-poll").write_text(poll, encoding="utf-8")
            target = self.commit(repo, "introduce verifier and application changes")

            check = {
                "id": 12, "name": "Test", "head_sha": target, "app": {"slug": "github-actions"},
                "status": "completed", "conclusion": "success",
                "details_url": "https://github.com/armagedongt/edabalans.ru/actions/runs/123/job/456",
            }
            job = {
                "id": 456, "run_id": 123, "run_attempt": 1, "name": "Test", "head_sha": target,
                "status": "completed", "conclusion": "success",
                "steps": [
                    {"name": name, "status": "completed", "conclusion": "success"}
                    for name in verify_ci.BACKEND_STEPS
                ],
            }
            payload = root / "responses.json"
            payload.write_text(json.dumps({"checks": {"check_runs": [check]}, "job": job}), encoding="utf-8")
            curl = bin_dir / "curl"
            curl.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "with open(os.environ['CI_RESPONSES'], encoding='utf-8') as file: data = json.load(file)\n"
                "print(json.dumps(data['checks' if sys.argv[-1].endswith('/check-runs') else 'job']))\n",
                encoding="utf-8",
            )
            curl.chmod(0o700)
            arg_log = root / "verified-base"
            env = {
                **os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
                "ALLOW_DATABASE_MIGRATIONS": "0", "FAIL_AFTER_INSTALL": "1",
                "INSTALLED_DIR": str(installed), "CI_RESPONSES": str(payload), "ARG_LOG": str(arg_log),
            }
            self.git(repo, "checkout", "--detach", previous)
            failure = subprocess.run(
                ["bash", "-c", deploy, "initial-deploy", target], capture_output=True, text=True, env=env,
            )
            self.assertEqual(67, failure.returncode, failure.stdout + failure.stderr)
            self.assertIn("Deployment failed; restoring", failure.stdout)
            self.assertEqual(previous, self.git(repo, "rev-parse", "HEAD").strip())
            self.assertEqual(previous, (state / "last-successful-sha").read_text().strip())
            self.assertTrue((installed / "edabalans-deploy-poll").is_file())
            self.assertTrue((installed / "edabalans-deploy").is_file())
            self.assertFalse((repo / "infra/deploy/edabalans-deploy-poll").exists())

            # The newly installed poll remains operational from the old checkout,
            # but a green aggregate check with missing Telegram evidence cannot deploy.
            env["FAIL_AFTER_INSTALL"] = "0"
            command = ["bash", str(installed / "edabalans-deploy-poll")]
            held = subprocess.run(command, capture_output=True, text=True, env=env)
            self.assertEqual(0, held.returncode, held.stdout + held.stderr)
            self.assertIn("Missing successful Build Telegram service", held.stdout)
            self.assertEqual(previous, self.git(repo, "rev-parse", "HEAD").strip())
            self.assertFalse(arg_log.exists())

            # A subsequent exact successful job allows the installed deploy copy to
            # receive the verified previous SHA and complete under the existing lock.
            job["steps"].extend(
                {"name": name, "status": "completed", "conclusion": "success"}
                for name in verify_ci.TELEGRAM_STEPS
            )
            payload.write_text(json.dumps({"checks": {"check_runs": [check]}, "job": job}), encoding="utf-8")
            resumed = subprocess.run(command, capture_output=True, text=True, env=env)
            self.assertEqual(0, resumed.returncode, resumed.stdout + resumed.stderr)
            self.assertIn("Production deployed successfully", resumed.stdout)
            self.assertEqual(previous, arg_log.read_text().strip())
            self.assertEqual(target, self.git(repo, "rev-parse", "HEAD").strip())
            self.assertEqual(target, (state / "last-successful-sha").read_text().strip())

    def test_routine_deploy_reuses_cached_base_images(self) -> None:
        source = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
        pull_pattern = r"docker compose build(?:[ \t]|\\\r?\n)*--pull"

        self.assertIn('docker compose build "${build_services[@]}"', source)
        self.assertIn('docker compose up -d --no-deps --wait --wait-timeout 180 "${runtime_services[@]}"', source)
        self.assertIn('if [[ "${compose_changed}" == "true" ]]', source)
        self.assertNotIn("docker compose build\n", source)
        self.assertIsNone(
            re.search(pull_pattern, source),
            "routine deploy must not force a Docker base-image pull",
        )
        self.assertIsNotNone(re.search(pull_pattern, "docker compose build \\\n  --pull"))

    @unittest.skipUnless(shutil.which("bash"), "restore selector requires Bash")
    def test_restore_selects_latest_complete_backup_set_before_touching_databases(self) -> None:
        source = (REPOSITORY_ROOT / "infra/scripts/test-restore-postgres.sh").read_text(encoding="utf-8")
        selection, _ = source.split('\ninstall -d -m 700 "${RESTORE_DIR}"', 1)
        selection = selection.replace('"/var/lock/edabalans-postgres-restore-test.lock"', '"/dev/null"')
        stubs = """
source() { :; }
export S3_ACCESS_KEY_ID=fake S3_SECRET_ACCESS_KEY=fake S3_REGION=fake S3_ENDPOINT=fake
flock() { return "$LOCK_STATUS"; }
docker() {
    case " $* " in
        *' --prefix postgres/edabalans- '*) printf '%s\\n' "$EDABALANS_KEYS" ;;
        *' --prefix postgres/nocodb_meta- '*) printf '%s\\n' "$NOCO_KEYS" ;;
        *) return 90 ;;
    esac
}
"""

        def keys(database: str, stamp: str) -> str:
            path = f"postgres/{database}-{stamp}.dump"
            return f"{path}\t{path}.sha256"

        older, newer = "20261214T000000Z", "20261215T000000Z"
        user_keys = f"{keys('edabalans', newer)}\n{keys('edabalans', older)}"
        noco_older = keys("nocodb_meta", older)
        noco_newer = keys("nocodb_meta", newer)
        cases = (
            ("partial newer set", f"{noco_older}\npostgres/nocodb_meta-{newer}.dump", "0", 0, older),
            ("complete newer set", f"{noco_older}\n{noco_newer}", "0", 0, newer),
            ("no complete set", "None", "0", 1, "No complete PostgreSQL backup set"),
            ("already locked", noco_newer, "1", 3, "Another PostgreSQL restore test"),
        )
        for label, noco_keys, lock_status, exit_code, message in cases:
            with self.subTest(case=label):
                result = subprocess.run(
                    ["bash", "-c", stubs + selection], capture_output=True, text=True,
                    env={**os.environ, "EDABALANS_KEYS": user_keys, "NOCO_KEYS": noco_keys, "LOCK_STATUS": lock_status},
                )
                self.assertEqual(exit_code, result.returncode, result.stderr)
                self.assertIn(message, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which("bash"), "deployment needs Bash")
    def test_app_host_requires_private_course_and_embedding_policy(self):
        source = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
        start = source.index('    app_headers="$(curl')
        gate = source[start:source.index("\nfi\n", start)]
        policy = "content-security-policy: frame-ancestors 'self' https://example.test"
        for status, cache, header, expected in (
            (401, "private, no-store", policy, 0),
            (401, "private", policy, 1),
            (200, "private, no-store", policy, 1),
            (500, "private, no-store", policy, 1),
            (401, "private, no-store", "", 1),
            (401, "private, no-store", policy + "\\r\\nx-frame-options: DENY", 1),
        ):
            with self.subTest(status=status, cache=cache, header=header):
                harness = f"""set -Eeuo pipefail
site_domain=example.test
curl() {{
    if [[ "$*" == *--fail* && {status} -ge 400 ]]; then return 22; fi
    printf "HTTP/2 {status}\\r\\ncache-control: {cache}\\r\\n{header}\\r\\n"
}}
{gate}
"""
                result = subprocess.run(["bash", "-c", harness], capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)

    @unittest.skipUnless(shutil.which("bash"), "deployment needs Bash")
    def test_deploy_checks_public_entry_and_protected_course(self):
        source = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
        start = source.index("# Public entry stays available")
        gate = source[start:source.index("curl --fail", source.index("Expected a non-cacheable", start))]
        for status, cache, entry, expected in (
            (401, "private, no-store", 0, 0), (401, "private, no-cache", 0, 1),
            (200, "private, no-store", 0, 1), (403, "private, no-store", 0, 1),
            (500, "private, no-store", 0, 1), (401, "private, no-store", 22, 22),
        ):
            with self.subTest(status=status, cache=cache, entry=entry):
                harness = f"""set -Eeuo pipefail
curl() {{
    case "$*" in
        *https://edabalans.ru/lk*) return {entry} ;;
        *https://edabalans.ru/apps/masterclass-course.html*)
            printf 'HTTP/2 {status}\\r\\ncache-control: {cache}\\r\\n' ;;
        *) return 99 ;;
    esac
}}
{gate}"""
                result = subprocess.run(["bash", "-s"], input=harness, text=True, capture_output=True)
                self.assertEqual(expected, result.returncode, result.stderr)

    def test_deploy_smoke_checks_the_public_blog_boundary(self) -> None:
        source = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")

        self.assertIn("https://похудение-это-есть.рф/blog", source)
        self.assertIn('[[ "${retired_blog_status}" != "410" ]]', source)
        self.assertIn("for retired_blog_path in / /articles/pochemu-yapontsy-hudye-a-ty-net; do", source)
        self.assertIn('https://blog.похудение-это-есть.рф${retired_blog_path}', source)
        self.assertIn("/sroki-pohudeniya", source)
        self.assertIn("/blog/media/13277231/01.png", source)
        self.assertIn("/sitemap.xml", source)
        self.assertIn("/robots.txt", source)
        self.assertIn("--retry 5 --retry-all-errors --retry-delay 3", source)

    def test_deploy_smoke_checks_the_three_temporary_favicon_pages(self) -> None:
        deploy = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")

        self.assertIn("favicon_page in black blue face", deploy)
        self.assertIn("/blog/favicon-tests/${favicon_page}", deploy)
        self.assertIn(
            "favicon-test-black.svg favicon-test-blue.svg favicon-test-face.png",
            deploy,
        )
        self.assertIn("/blog/assets/${favicon_asset}", deploy)

    def test_blog_host_does_not_expose_the_owner_editor_surface(self) -> None:
        source = (REPOSITORY_ROOT / "infra/caddy/Caddyfile").read_text(encoding="utf-8")
        blog_block = source.split("{$BLOG_DOMAIN} {", 1)[1]

        self.assertNotIn("handle /blog/drafts/*", blog_block)
        self.assertNotIn("handle /admin/api/blog/articles*", blog_block)
        self.assertNotIn("handle /admin/*", blog_block)

    def test_favicon_is_served_and_smoke_checked_on_every_managed_domain(self) -> None:
        source = (REPOSITORY_ROOT / "infra/caddy/Caddyfile").read_text(encoding="utf-8")
        deploy = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")

        self.assertEqual(
            source.count("@brand_icons path /favicon.ico /favicon.png /apple-touch-icon.png"),
            1,
        )
        self.assertEqual(source.count("handle @brand_icons"), 1)
        for domain in (
            "edabalans.ru",
            "www.edabalans.ru",
            "api.edabalans.ru",
            "app.edabalans.ru",
            "go.похудение-это-есть.рф",
            "похудение-это-есть.рф",
        ):
            self.assertIn(domain, deploy)
        self.assertIn('"https://${favicon_domain}/favicon.ico"', deploy)

    def test_go_robokassa_probe_keeps_explicit_status_and_return_routes(self) -> None:
        source = (REPOSITORY_ROOT / "infra/caddy/Caddyfile").read_text(
            encoding="utf-8"
        )
        deploy = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(
            encoding="utf-8"
        )
        compose = (REPOSITORY_ROOT / "compose.yaml").read_text(encoding="utf-8")

        self.assertIn(
            "@robokassa_test_pages path /robokassa-test /robokassa-test/start "
            "/robokassa-live-probe /robokassa-live-probe/start",
            source,
        )
        self.assertIn("handle /integrations/robokassa/result2", source)
        self.assertIn(
            "@robokassa_test_returns path /payments/robokassa/success "
            "/payments/robokassa/fail /payments/robokassa/live-probe-success "
            "/payments/robokassa/live-probe-fail",
            source,
        )
        self.assertIn("method GET", source)
        self.assertIn(
            "^/api/payments/robokassa/[0-9]+/status$",
            source,
        )
        self.assertNotIn("handle /api/payments/robokassa/*", source)
        self.assertNotIn("handle /robokassa-test*", source)
        self.assertNotIn("handle /payments/robokassa/*", source)
        self.assertIn(
            "https://go.похудение-это-есть.рф/robokassa-test",
            deploy,
        )
        self.assertIn(
            'ROBOKASSA_LIVE_PROBE_ENABLED: "${ROBOKASSA_LIVE_PROBE_ENABLED:-false}"',
            compose,
        )

    def test_go_public_intensive_redirect_uses_configured_host_and_attribution(self) -> None:
        source = (REPOSITORY_ROOT / "infra/caddy/Caddyfile").read_text(
            encoding="utf-8"
        )
        deploy = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(
            encoding="utf-8"
        )

        self.assertIn("@intensive_public path /intensiv /intensiv/", source)
        self.assertIn(
            "redir https://{$SITE_DOMAIN}/intensive{?query} 307",
            source,
        )
        self.assertLess(
            source.index("@intensive_public"),
            source.index("@short path_regexp"),
        )
        self.assertIn(
            "https://go.похудение-это-есть.рф/intensiv?utm_source=deploy-smoke&yclid=deploy-smoke",
            deploy,
        )
        self.assertIn(
            "location: https://${site_domain}/intensive?utm_source=deploy-smoke&yclid=deploy-smoke",
            deploy,
        )

    def test_ci_builds_and_tests_only_changed_application_services(self) -> None:
        source = (REPOSITORY_ROOT / ".github/workflows/production.yml").read_text(encoding="utf-8")

        self.assertIn("id: impact", source)
        fields = "migration startup_data backend telegram caddy compose wiki_backend api_only"
        self.assertIn(f"read -r {fields} < <(", source)
        for flag in fields.split():
            with self.subTest(output=flag):
                outputs = [
                    line.strip() for line in source.splitlines()
                    if f'echo "{flag}=' in line and "GITHUB_OUTPUT" in line
                ]
                self.assertEqual(outputs, [f'echo "{flag}=${flag}" >> "$GITHUB_OUTPUT"'])
        self.assertIn("bash infra/deploy/classify-deploy-impact", source)
        self.assertEqual(source.count("if: steps.impact.outputs.backend == 'true'"), 4)
        self.assertIn("Run Wiki documentation tests", source)
        self.assertIn("if: steps.impact.outputs.wiki_backend == 'true'", source)
        self.assertEqual(source.count("steps.impact.outputs.wiki_backend != 'true'"), 4)
        self.assertEqual(source.count("steps.impact.outputs.api_only != 'true'"), 3)
        self.assertNotIn("api_only", source.split("name: Run backend tests")[1].split("shell: bash")[0])
        self.assertIn('diff --name-only -z "$IMPACT_BASE" "$GITHUB_SHA" -- docs/', source)
        self.assertEqual(source.count("if: steps.impact.outputs.telegram == 'true'"), 2)
        self.assertIn("if: steps.impact.outputs.migration == 'true'", source)
        self.assertIn(
            "BLOG_QA_BASE_URL=http://127.0.0.1:8790 npm --prefix backend/tests/browser run test:blog-draft-authoring",
            source,
        )
        self.assertIn("Base.metadata.create_all(engine)", source)

    @unittest.skipUnless(shutil.which("bash"), "deployment needs Bash")
    def test_compose_only_does_not_force_caddy_restart(self):
        source = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
        start = source.index("start_changed_services()")
        function = source[start:source.index("\n}\n", start) + 2]
        for caddy_diff, expected in ((0, 0), (1, 1)):
            with self.subTest(caddy_diff=caddy_diff):
                harness = f"""set -Eeuo pipefail
PREVIOUS_SHA=old TARGET_SHA=new compose_changed=true caddy_changed=true
git() {{ return {caddy_diff}; }}
docker() {{ echo "$*"; }}
{function}
start_changed_services
"""
                result = subprocess.run(["bash", "-c", harness], capture_output=True, text=True, check=True)
                self.assertEqual(expected, result.stdout.count("--force-recreate"))
                self.assertIn("compose up -d --remove-orphans", result.stdout)

    def test_poll_defers_without_reusing_ci_results(self):
        target = "a" * 40
        previous = "b" * 40
        with tempfile.TemporaryDirectory() as directory:
            argv = ["poll", "owner/project", previous, target, directory]
            with patch.object(verify_ci.sys, "argv", argv), patch.object(verify_ci.time, "time", return_value=1000) as clock:
                with patch.object(verify_ci, "verify") as verify:
                    verify.return_value = "in progress"
                    self.assertEqual(1, verify_ci.main())
                    self.assertEqual(1, verify_ci.main())
                    self.assertEqual(2, verify.call_count)
                    argv[3] = "c" * 40
                    verify.side_effect = verify_ci.RateLimited(1500)
                    self.assertEqual(1, verify_ci.main())
                    argv[3] = target
                    clock.return_value = 1499
                    self.assertEqual(1, verify_ci.main())
                    self.assertEqual(3, verify.call_count)
                    clock.return_value = 1500
                    verify.side_effect = None
                    verify.return_value = None
                    self.assertEqual(0, verify_ci.main())
                    self.assertEqual(4, verify.call_count)

    def test_poll_only_defers_when_github_reports_exhausted_quota(self):
        def run(*args, stderr, **kwargs):
            stderr.write(response)
            return subprocess.CompletedProcess(args, 22)

        with patch.object(verify_ci.subprocess, "run", side_effect=run), patch.object(verify_ci.time, "time", return_value=1000):
            for status, remaining, error in (
                (403, 0, verify_ci.RateLimited), (429, 0, verify_ci.RateLimited),
                (403, 1, subprocess.CalledProcessError), (500, 0, subprocess.CalledProcessError),
            ):
                response = f"HTTP/2 {status}\r\nx-ratelimit-remaining: {remaining}\r\nx-ratelimit-reset: 1500\r\n".encode()
                with self.assertRaises(error):
                    verify_ci.github_get("owner/project", "checks")

    def test_ci_requires_exact_target_success_for_every_affected_service(self) -> None:
        repository = "example/project"
        previous, target = "a" * 40, "c" * 40

        def step(name, conclusion="success"):
            return {"name": name, "status": "completed", "conclusion": conclusion}

        backend_steps = [step(name) for name in verify_ci.BACKEND_STEPS]
        bot_steps = [step(name) for name in verify_ci.TELEGRAM_STEPS]
        check = {
            "id": 12, "name": "Test", "head_sha": target,
            "app": {"slug": "github-actions"}, "status": "completed",
            "conclusion": "success", "started_at": "2026-12-18T12:00:00Z",
            "details_url": f"https://github.com/{repository}/actions/runs/123/job/456",
        }
        job = {
            "id": 456, "run_id": 123, "run_attempt": 1, "name": "Test",
            "head_sha": target, "status": "completed", "conclusion": "success",
            "steps": backend_steps + [step(name, "skipped") for name in verify_ci.TELEGRAM_STEPS],
        }
        calls = []

        def verify(impact_flags, checks=None, job_data=None):
            calls.clear()

            def fetch(repo, path):
                self.assertEqual(repository, repo)
                calls.append(path)
                if path == f"commits/{target}/check-runs":
                    return {"check_runs": [check] if checks is None else checks}
                self.assertEqual("actions/jobs/456", path)
                return job if job_data is None else job_data

            def impact(base, head):
                self.assertEqual((previous, target), (base, head))
                return (*impact_flags, False) if len(impact_flags) == 3 else impact_flags

            return verify_ci.verify(repository, previous, target, fetch=fetch, impact=impact)

        isolated = (True, False, False, True)
        api_job = {**job, "steps": backend_steps[:2]}
        self.assertIsNone(verify(isolated, job_data=api_job))
        self.assertIn("Run backend browser", verify((True, False, False), job_data=api_job))
        self.assertIn("Run backend tests", verify(isolated, job_data={**job, "steps": backend_steps[:1]}))
        self.assertIsNone(verify((True, False, False)))
        self.assertIsNone(verify((False, False, False)))
        self.assertIn("deployed_base=" + previous, verify((True, True, False)))
        self.assertIn("Build Telegram service", verify((False, True, False)))
        self.assertIsNone(verify((True, True, False), job_data={**job, "steps": backend_steps + bot_steps}))
        self.assertIn("Run backend tests", verify((True, False, False), job_data={**job, "steps": backend_steps[:1]}))
        self.assertIn("Run backend browser", verify((True, False, False), job_data={**job, "steps": backend_steps[:2] + [step(verify_ci.BACKEND_STEPS[2], "failure")]}))
        self.assertIn("Build backend", verify((True, False, False), job_data={**job, "steps": backend_steps + backend_steps[:1]}))
        self.assertIn("identity", verify((True, False, False), job_data={**job, "head_sha": previous}))
        self.assertIn("identity", verify((True, False, False), job_data={**job, "run_id": 999}))
        self.assertIn("identity", verify((True, False, False), job_data={**job, "id": 999}))
        self.assertIn("identity", verify((True, False, False), checks=[{**check, "details_url": "https://invalid.example/job/456"}]))
        self.assertEqual([f"commits/{target}/check-runs"], calls)
        self.assertIn("target revision", verify((True, False, False), checks=[{**check, "head_sha": previous}]))
        self.assertIn("Latest Test", verify((True, False, False), checks=[check, {**check, "id": 13, "status": "queued", "started_at": None}]))
        self.assertEqual([f"commits/{target}/check-runs"], calls)
        self.assertIn("missing", verify((False, False, False), checks=[]))
        wiki_steps = [step(name) for name in verify_ci.WIKI_STEPS]
        wiki_job = {**job, "steps": wiki_steps}
        self.assertIsNone(verify((True, False, True), job_data=wiki_job))
        mixed_job = {**job, "steps": wiki_steps + bot_steps}
        self.assertIsNone(verify((True, True, True), job_data=mixed_job))
        self.assertIn("Build Telegram service", verify((True, True, True), job_data=wiki_job))
        self.assertIn("Run Telegram service tests", verify((True, True, True), job_data={**mixed_job, "steps": mixed_job["steps"][:-1]}))
        self.assertIn("Run Wiki documentation tests", verify((True, True, True), job_data={**job, "steps": backend_steps[:1] + bot_steps}))
        self.assertIn("Run backend tests", verify((True, True, False), job_data=mixed_job))
        self.assertIsNone(verify((True, True, True), job_data={**job, "steps": backend_steps + bot_steps}))
        self.assertIn("Run backend tests", verify((True, False, False), job_data=wiki_job))
        self.assertIn("Run backend tests", verify((True, True, False), job_data=wiki_job))
        self.assertIn("Run Wiki documentation tests", verify((True, False, True), job_data={**job, "steps": wiki_steps[:1]}))
        self.assertIsNone(verify((True, False, True)))  # full checks also cover Wiki publication

    def test_ci_classifier_uses_target_policy_and_rejects_bad_flags(self) -> None:
        previous, target = "a" * 40, "c" * 40
        with patch.object(verify_ci.subprocess, "check_output", side_effect=[b"classifier", b"false false true true false false\n"]) as run:
            self.assertEqual((True, True, False, False), verify_ci.classify(previous, target))
            self.assertEqual([
                ((["git", "show", f"{target}:infra/deploy/classify-deploy-impact"],), {}),
                ((["bash", "-s", "--", ".", previous, target],), {"input": b"classifier", "env": {**os.environ, "EDABALANS_INCLUDE_WIKI_PROFILE": "1", "EDABALANS_INCLUDE_API_PROFILE": "1"}}),
            ], [(call.args, call.kwargs) for call in run.call_args_list])
        with patch.object(verify_ci.subprocess, "check_output", side_effect=[b"classifier", b"false false false unknown false false"]):
            with self.assertRaises(ValueError):
                verify_ci.classify(previous, target)

        with patch.object(verify_ci.subprocess, "check_output", side_effect=[b"classifier", b"false false true false false false true"]):
            self.assertEqual((True, False, True, False), verify_ci.classify(previous, target))
        with patch.object(verify_ci.subprocess, "check_output", side_effect=[b"classifier", b"false false true true false false true"]):
            self.assertEqual((True, True, True, False), verify_ci.classify(previous, target))
        with patch.object(verify_ci.subprocess, "check_output", side_effect=[b"classifier", b"false false true false false false false true"]):
            self.assertEqual((True, False, False, True), verify_ci.classify(previous, target))
        for flags in (b"false false true false false false true true",
                      b"false false true true false false false true",
                      b"false false true false true false false true",
                      b"false false true false false true false true",
                      b"true false true true false false true", b"false true true true false false true",
                      b"false false false true false false true", b"false false true true true false true",
                      b"false false true true false true true"):
            with self.subTest(flags=flags), patch.object(
                verify_ci.subprocess, "check_output", side_effect=[b"classifier", flags]
            ):
                with self.assertRaises(ValueError):
                    verify_ci.classify(previous, target)

    @unittest.skipUnless(shutil.which("bash"), "deploy classifier requires bash")
    def test_api_profile_uses_the_entire_installed_range(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            self.git(repo, "init")
            self.git(repo, "config", "user.email", "test@example.com")
            self.git(repo, "config", "user.name", "Test")
            paths = [
                "backend/app/vk_connection.py", "backend/tests/test_vk_connection.py",
                "docs/knowledge-base/EXTERNAL_ACCOUNTS.md",
                "backend/app/main.py", "backend/app/config.py", "compose.yaml",
                "infra/caddy/Caddyfile", "backend/app/static/apps/strength.html",
                "backend/tests/browser/strength-entry-loading.e2e.mjs",
                "backend/app/auth.py", "infra/deploy/edabalans-deploy-poll",
                "telegram-bot/service/app/main.py", "backend/migrations/versions/one.py",
            ]
            for name in paths:
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("original\n", encoding="utf-8")
            base = self.commit(repo, "installed")

            def profile(previous, target):
                result = subprocess.run(
                    ["bash", str(CLASSIFIER), str(repo), previous, target],
                    check=True, capture_output=True, text=True,
                    env={**os.environ, "EDABALANS_INCLUDE_WIKI_PROFILE": "1",
                         "EDABALANS_INCLUDE_API_PROFILE": "1"},
                ).stdout.split()
                self.assertEqual(8, len(result))
                return result[-1] == "true"

            for name in paths[:3]:
                (repo / name).write_text("updated\n", encoding="utf-8")
            isolated = self.commit(repo, "isolated VK")
            self.assertTrue(profile(base, isolated))
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, base, isolated))
            for name in paths[3:]:
                with self.subTest(path=name):
                    self.git(repo, "checkout", "--detach", isolated)
                    (repo / name).write_text("other change\n", encoding="utf-8")
                    mixed = self.commit(repo, "mixed")
                    self.assertFalse(profile(base, mixed))
                    (repo / paths[0]).write_text("second VK edit\n", encoding="utf-8")
                    next_vk = self.commit(repo, "new push")
                    self.assertTrue(profile(mixed, next_vk))
                    self.assertFalse(profile(base, next_vk))
            self.git(repo, "checkout", "--detach", isolated)
            (repo / paths[0]).unlink()
            self.assertFalse(profile(base, self.commit(repo, "deleted route")))

    @unittest.skipUnless(shutil.which("bash"), "deploy classifier requires bash")
    def test_wiki_profile_requires_only_existing_regular_wiki_documents_in_actual_range(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            self.git(repo, "init")
            self.git(repo, "config", "user.email", "test@example.com")
            self.git(repo, "config", "user.name", "Test")
            paths = [
                "docs/knowledge-base/current.md", "docs/OPERATIONS.md",
                "docs/knowledge-base/ARTICLE_STANDARD.md", "docs/plans/PLAN.md",
                "backend/app/main.py", "docs/modules.toml", "content/blog/article.md",
                "backend/app/static/site.js", "telegram-bot/service/app/seed.py",
                "telegram-bot/service/requirements.txt", "compose.yaml", "infra/caddy/Caddyfile",
                "infra/deploy/edabalans-deploy-poll", "backend/migrations/versions/one.py",
            ]
            for name in paths:
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("original\n", encoding="utf-8")
            bot = repo / "telegram-bot/service/app/logic.py"
            test = repo / "telegram-bot/service/tests/test_logic.py"
            for path in (bot, test):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("original\n", encoding="utf-8")
            base = self.commit(repo, "installed")

            def profile(previous, target):
                result = subprocess.run(
                    ["bash", str(CLASSIFIER), str(repo), previous, target],
                    check=True, capture_output=True, text=True,
                    env={**os.environ, "EDABALANS_INCLUDE_WIKI_PROFILE": "1"},
                ).stdout.strip().split()
                return tuple(value == "true" for value in result)

            (repo / paths[0]).write_text("changed\n", encoding="utf-8")
            (repo / paths[1]).write_text("changed\n", encoding="utf-8")
            docs = self.commit(repo, "Wiki documentation")
            self.assertEqual((False, False, True, False, False, False, True), profile(base, docs))
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, base, docs))
            for path in (bot, test):
                path.write_text("updated\n", encoding="utf-8")
            mixed = self.commit(repo, "bot and Wiki")
            self.assertEqual((False, False, True, True, False, False, True), profile(base, mixed))
            self.assertEqual((False, False, False, True, False, False, False), profile(docs, mixed))
            self.assertEqual((False, False, True, True, False, False), self.classify(repo, base, mixed))
            (repo / paths[4]).write_text("runtime changed\n", encoding="utf-8")
            runtime = self.commit(repo, "runtime")
            (repo / paths[0]).write_text("next docs\n", encoding="utf-8")
            next_docs = self.commit(repo, "later docs")
            self.assertTrue(profile(runtime, next_docs)[6])
            self.assertFalse(profile(docs, next_docs)[6])
            self.assertFalse(profile(base, next_docs)[6])
            for name in paths[2:]:
                with self.subTest(path=name):
                    self.git(repo, "checkout", "--detach", mixed)
                    (repo / name).write_text("changed file\n", encoding="utf-8")
                    changed = self.commit(repo, "excluded change")
                    self.assertFalse(profile(base, changed)[6])
            self.git(repo, "checkout", "--detach", docs)
            self.git(repo, "rm", paths[0])
            removed = self.commit(repo, "deleted doc")
            self.assertFalse(profile(base, removed)[6])
            self.git(repo, "checkout", "--detach", docs)
            (repo / "docs/knowledge-base/new.md").write_text("new\n", encoding="utf-8")
            added = self.commit(repo, "new doc")
            self.assertFalse(profile(base, added)[6])
            self.git(repo, "checkout", "--detach", docs)
            self.git(repo, "mv", paths[0], "docs/knowledge-base/renamed.md")
            renamed = self.commit(repo, "renamed doc")
            self.assertFalse(profile(base, renamed)[6])
            self.git(repo, "checkout", "--detach", docs)
            self.git(repo, "update-index", "--chmod=+x", paths[0])
            self.git(repo, "commit", "-m", "mode change")
            mode = self.git(repo, "rev-parse", "HEAD").strip()
            self.assertFalse(profile(base, mode)[6])

    @unittest.skipUnless(shutil.which("bash"), "deploy classifier requires bash")
    def test_ci_range_includes_uninstalled_earlier_push(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            self.git(repo, "init")
            self.git(repo, "config", "user.email", "test@example.com")
            self.git(repo, "config", "user.name", "Test")
            (repo / "README.md").write_text("installed\n", encoding="utf-8")
            installed = self.commit(repo, "installed")
            bot = repo / "telegram-bot" / "service" / "app" / "logic.py"
            bot.parent.mkdir(parents=True)
            bot.write_text("VALUE = 2\n", encoding="utf-8")
            uninstalled = self.commit(repo, "bot change")
            fixture = repo / "backend" / "tests" / "test_pricing.py"
            fixture.parent.mkdir(parents=True)
            fixture.write_text("# fixture\n", encoding="utf-8")
            target = self.commit(repo, "fixture update")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, uninstalled, target))
            self.assertEqual((False, False, True, True, False, False), self.classify(repo, installed, target))
            self.git(repo, "rm", str(bot.relative_to(repo)))
            reverted = self.commit(repo, "revert bot change")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, installed, reverted))

    def test_poll_passes_verified_base_and_deploy_rechecks_after_lock(self) -> None:
        poll = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy-poll").read_text(encoding="utf-8")
        deploy = (REPOSITORY_ROOT / "infra/deploy/edabalans-deploy").read_text(encoding="utf-8")
        workflow = (REPOSITORY_ROOT / ".github/workflows/production.yml").read_text(encoding="utf-8")
        self.assertIn('$(cat "${LAST_SUCCESSFUL_FILE}")', poll)
        self.assertIn('python3 - "${REPOSITORY}" "${CURRENT_SHA}" "${TARGET_SHA}"', poll)
        self.assertIn('edabalans-deploy "${TARGET_SHA}" "${CURRENT_SHA}"', poll)
        self.assertLess(deploy.index('flock --nonblock 9'), deploy.index('"${previous_sha}" != "${VERIFIED_PREVIOUS_SHA}"'))
        self.assertLess(deploy.index('"${previous_sha}" != "${VERIFIED_PREVIOUS_SHA}"'), deploy.index('deployment_started=true'))
        self.assertIn('workflow_dispatch:', workflow)
        self.assertIn('git merge-base --is-ancestor "$before" "$GITHUB_SHA"', workflow)
        self.assertIn('--base "$IMPACT_BASE" --head "$GITHUB_SHA"', workflow)

    @unittest.skipUnless(shutil.which("bash"), "deploy classifier requires bash")
    def test_backup_impact_classification_uses_real_git_diffs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            self.git(repo, "init")
            self.git(repo, "config", "user.email", "test@example.com")
            self.git(repo, "config", "user.name", "Test")
            main = repo / "telegram-bot" / "service" / "app" / "main.py"
            seed = repo / "telegram-bot" / "service" / "app" / "seed.py"
            backend = repo / "backend" / "app" / "main.py"
            migration = repo / "backend" / "migrations" / "versions" / "001.py"
            docs = repo / "docs" / "OPERATIONS.md"
            caddy = repo / "infra" / "caddy" / "Caddyfile"
            blog_article = repo / "content" / "blog" / "articles" / "one.md"
            editorial_material = (
                repo / "content" / "masterclass" / "editorial" / "materials" / "русский-материал.md"
            )
            messenger_template = repo / "content" / "design-workflow" / "templates" / "social-contact-buttons" / "index.html"
            main.parent.mkdir(parents=True)
            backend.parent.mkdir(parents=True)
            migration.parent.mkdir(parents=True)
            docs.parent.mkdir(parents=True)
            caddy.parent.mkdir(parents=True)
            blog_article.parent.mkdir(parents=True)
            editorial_material.parent.mkdir(parents=True)
            messenger_template.parent.mkdir(parents=True)
            main.write_text(
                "def start():\n"
                "        seed_defaults(\n"
                "            session,\n"
                "        )\n",
                encoding="utf-8",
            )
            seed.write_text("DEFAULT = 1\n", encoding="utf-8")
            backend.write_text("VALUE = 1\n", encoding="utf-8")
            docs.write_text("operations\n", encoding="utf-8")
            caddy.write_text("example.com\n", encoding="utf-8")
            blog_article.write_text("first version\n", encoding="utf-8")
            editorial_material.write_text("first version\n", encoding="utf-8")
            messenger_template.write_text("first messenger version\n", encoding="utf-8")
            (repo / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
            (repo / "README.md").write_text("base\n", encoding="utf-8")
            base = self.commit(repo, "base")

            (repo / "README.md").write_text("code only\n", encoding="utf-8")
            code_only = self.commit(repo, "code only")
            self.assertEqual((False, False, False, False, False, False), self.classify(repo, base, code_only))

            backend.write_text("VALUE = 2\n", encoding="utf-8")
            backend_sha = self.commit(repo, "backend")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, code_only, backend_sha))

            docs.write_text("updated operations\n", encoding="utf-8")
            docs_sha = self.commit(repo, "docs")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, backend_sha, docs_sha))

            blog_article.write_text("second version\n", encoding="utf-8")
            blog_sha = self.commit(repo, "blog content")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, docs_sha, blog_sha))

            editorial_material.write_text("second version\n", encoding="utf-8")
            editorial_sha = self.commit(repo, "masterclass editorial content")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, blog_sha, editorial_sha))

            service_email = repo / "content" / "service-messages" / "email" / "tilda-transfer.md"
            service_email.parent.mkdir(parents=True)
            service_email.write_text("Updated subject\n", encoding="utf-8")
            email_sha = self.commit(repo, "service email template")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, editorial_sha, email_sha))

            messenger_template.write_text("updated messenger version\n", encoding="utf-8")
            messenger_sha = self.commit(repo, "messenger template only")
            self.assertEqual((False, False, True, False, False, False), self.classify(repo, email_sha, messenger_sha))

            migration.write_text("migration\n", encoding="utf-8")
            migration_sha = self.commit(repo, "migration")
            self.assertEqual((True, False, True, False, False, False), self.classify(repo, messenger_sha, migration_sha))

            seed.write_text("DEFAULT = 2\n", encoding="utf-8")
            seed_sha = self.commit(repo, "seed")
            self.assertEqual((False, True, False, True, False, False), self.classify(repo, migration_sha, seed_sha))

            main.write_text(main.read_text(encoding="utf-8") + "VALUE = 1\n", encoding="utf-8")
            unrelated_main = self.commit(repo, "unrelated main")
            self.assertEqual((False, False, False, True, False, False), self.classify(repo, seed_sha, unrelated_main))

            main.write_text(
                main.read_text(encoding="utf-8").replace("            session,", "            session,\n            new_default=True,"),
                encoding="utf-8",
            )
            changed_call = self.commit(repo, "startup call")
            self.assertEqual((False, True, False, True, False, False), self.classify(repo, unrelated_main, changed_call))

            caddy.write_text("updated.example.com\n", encoding="utf-8")
            caddy_sha = self.commit(repo, "caddy")
            self.assertEqual((False, False, False, False, True, False), self.classify(repo, changed_call, caddy_sha))

            (repo / "compose.yaml").write_text("services:\n  backend: {}\n", encoding="utf-8")
            compose_sha = self.commit(repo, "compose")
            self.assertEqual((False, False, True, True, True, True), self.classify(repo, caddy_sha, compose_sha))

    def classify(self, repo: Path, previous: str, target: str) -> tuple[bool, bool, bool, bool, bool, bool]:
        result = subprocess.run(
            ["bash", str(CLASSIFIER), str(repo), previous, target],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip().split()
        self.assertEqual(6, len(result))
        return tuple(value == "true" for value in result)  # type: ignore[return-value]

    def commit(self, repo: Path, message: str) -> str:
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-m", message)
        return self.git(repo, "rev-parse", "HEAD").strip()

    @staticmethod
    def git(repo: Path, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout


if __name__ == "__main__":
    unittest.main()
