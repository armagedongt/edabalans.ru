from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CLASSIFIER = REPOSITORY_ROOT / "infra" / "deploy" / "classify-deploy-impact"
PUBLIC_SITE_PUBLISHER = REPOSITORY_ROOT / "tools" / "publish_public_site_content.ps1"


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
    if [[ "$*" == *'--write-out'* ]]; then printf 410; fi
}
"""
            deploy = stand_ins + deploy

            state.mkdir()
            pending_record = f"{previous} {target}\n"
            (state / "last-successful-sha").write_text(previous + "\n", encoding="utf-8")
            environment = {**os.environ, "ALLOW_DATABASE_MIGRATIONS": "1", "FAIL_HEALTH": "1"}
            self.git(repo, "checkout", "--detach", previous)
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
        self.assertIn("bash infra/deploy/classify-deploy-impact", source)
        self.assertEqual(source.count("if: steps.impact.outputs.backend == 'true'"), 4)
        self.assertEqual(source.count("if: steps.impact.outputs.telegram == 'true'"), 2)
        self.assertIn("if: steps.impact.outputs.migration == 'true'", source)
        self.assertIn(
            "BLOG_QA_BASE_URL=http://127.0.0.1:8790 npm --prefix backend/tests/browser run test:blog-draft-authoring",
            source,
        )
        self.assertIn("Base.metadata.create_all(engine)", source)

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
