"""Check CI coverage of the actual installed-to-target production range."""

import json
import re
import subprocess
import sys


BACKEND_STEPS = (
    "Build backend",
    "Run backend tests",
    "Run backend browser and frontend regression tests",
)
TELEGRAM_STEPS = ("Build Telegram service", "Run Telegram service tests")


def github_get(repository, path):
    result = subprocess.run(
        [
            "curl", "--fail", "--silent", "--show-error", "--max-time", "20",
            "--header", "Accept: application/vnd.github+json",
            "--header", "X-GitHub-Api-Version: 2022-11-28",
            f"https://api.github.com/repos/{repository}/{path}",
        ],
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def classify(previous, target):
    # Match the deployment's target revision and actual installed baseline.
    script = subprocess.check_output(
        ["git", "show", f"{target}:infra/deploy/classify-deploy-impact"],
    )
    flags = subprocess.check_output(
        ["bash", "-s", "--", ".", previous, target], input=script,
    ).decode("ascii").split()
    if len(flags) != 6 or any(flag not in {"true", "false"} for flag in flags):
        raise ValueError("Invalid deploy classifier output")
    return flags[2] == "true", flags[3] == "true"


def verify(repository, previous, target, *, fetch=github_get, impact=classify):
    checks = fetch(repository, f"commits/{target}/check-runs")
    runs = [
        run for run in checks["check_runs"]
        if run.get("name") == "Test" and run.get("app", {}).get("slug") == "github-actions"
    ]
    if not runs:
        return "Test check is missing"
    # A newly queued check can lack started_at. Its newer check ID must still
    # supersede an earlier successful check for the same SHA.
    selected = max(runs, key=lambda run: run["id"])
    if selected.get("head_sha") != target:
        return "Test check does not belong to the target revision"
    if selected.get("status") != "completed" or selected.get("conclusion") != "success":
        return "Latest Test check is not successful"

    details = re.fullmatch(
        rf"https://github\.com/{re.escape(repository)}/actions/runs/([0-9]+)/job/([0-9]+)",
        selected.get("details_url") or "",
    )
    if details is None:
        return "Test job identity is unavailable"
    run_id, job_id = (int(value) for value in details.groups())
    job = fetch(repository, f"actions/jobs/{job_id}")
    if (
        job.get("id") != job_id or job.get("run_id") != run_id or
        job.get("head_sha") != target or job.get("name") != "Test" or
        job.get("status") != "completed" or job.get("conclusion") != "success"
    ):
        return "Test job identity or result does not match the successful check"

    backend, telegram = impact(previous, target)
    required = (BACKEND_STEPS if backend else ()) + (TELEGRAM_STEPS if telegram else ())
    for name in required:
        matching = [step for step in job["steps"] if step.get("name") == name]
        if (
            len(matching) != 1 or matching[0].get("status") != "completed" or
            matching[0].get("conclusion") != "success"
        ):
            return f"Missing successful {name}; dispatch Test on main with deployed_base={previous}"
    return None


def main():
    repository, previous, target = sys.argv[1:]
    try:
        reason = verify(repository, previous, target)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(f"Cannot establish CI coverage for {target}: {error}", file=sys.stderr)
        return 2
    if reason is not None:
        print(f"Commit {target} is not deployable yet: {reason}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
