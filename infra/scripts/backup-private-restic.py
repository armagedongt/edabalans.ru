#!/usr/bin/env python3
"""Encrypted, incremental server-file recovery snapshots, separate from database dumps."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from zoneinfo import ZoneInfo

CONFIG = Path("/root/.config/edabalans/server-restic-sources.json")


def run_restic(config, *args, output=False):
    env = os.environ.copy()
    env.update(AWS_ACCESS_KEY_ID=env["S3_ACCESS_KEY_ID"], AWS_SECRET_ACCESS_KEY=env["S3_SECRET_ACCESS_KEY"],
               AWS_DEFAULT_REGION=env["S3_REGION"], RESTIC_REPOSITORY=config["repository"],
               RESTIC_PASSWORD_FILE=config["password_file"])
    command = ["restic", "--no-cache", "-o", f"s3.storage-class={config['storage_class']}", *args]
    result = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        log = Path(config["state"]) / "last-error.log"
        log.write_bytes(result.stdout + b"\n" + result.stderr)
        os.chmod(log, 0o600)
        raise RuntimeError(f"restic {args[0]} failed (exit {result.returncode}); see private server log")
    return result.stdout if output else None


def excluded(path, exclusions):
    return any(path == item or item in path.parents for item in exclusions)


def sqlite_files(sources, exclusions):
    for source in sources:
        if excluded(source, exclusions):
            continue
        if source.is_file() and not source.is_symlink():
            candidates = [source]
        else:
            candidates = []
            for directory, folders, files in os.walk(source, followlinks=False):
                parent = Path(directory)
                folders[:] = [name for name in folders if not excluded(parent / name, exclusions) and not (parent / name).is_symlink()]
                candidates.extend(parent / name for name in files)
        for path in candidates:
            if excluded(path, exclusions) or path.is_symlink():
                continue
            try:
                if not stat.S_ISREG(path.stat().st_mode):
                    continue
                if path.name.endswith(("-wal", "-shm", "-journal")):
                    continue
                with path.open("rb") as handle:
                    if handle.read(16) == b"SQLite format 3\x00":
                        yield path
            except FileNotFoundError:
                # Restic independently reports files lost during its snapshot walk.
                continue


def stage_sqlite(paths, stage):
    records, excludes = [], []
    for path in paths:
        target = stage / "sqlite" / path.relative_to("/")
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        metadata = path.stat()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30)) as source, closing(sqlite3.connect(target)) as copy:
            source.backup(copy)
            if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("Staged SQLite did not pass quick_check")
        os.chmod(target, 0o600)
        records.append({"original": str(path), "snapshot": str(target.relative_to(stage)), "mode": stat.S_IMODE(metadata.st_mode),
                        "uid": metadata.st_uid, "gid": metadata.st_gid, "bytes": target.stat().st_size})
        excludes.extend([str(path), *(str(path) + suffix for suffix in ("-wal", "-shm", "-journal"))])
    return records, excludes


def select_kind(now, snapshots):
    local = now.astimezone(ZoneInfo("Europe/Moscow"))
    sunday = local.date() - timedelta(days=(local.weekday() + 1) % 7)
    if local.weekday() == 6:
        return "weekly"
    for snapshot in snapshots:
        if snapshot.get("hostname") == "edabalans-prod" and set(snapshot.get("tags") or []) == {"weekly"}:
            date = datetime.fromisoformat(snapshot["time"].replace("Z", "+00:00"))
            if date.astimezone(ZoneInfo("Europe/Moscow")).date() >= sunday:
                return "daily"
    return "weekly"


def snapshot_time(snapshot):
    return datetime.fromisoformat(snapshot["time"].replace("Z", "+00:00"))


def expired_ids(snapshots, tag, days, now):
    accepted = [item for item in snapshots if item.get("hostname") == "edabalans-prod" and set(item.get("tags") or []) == {tag}]
    pending = [item for item in snapshots if item.get("hostname") == "edabalans-prod" and set(item.get("tags") or []) == {"pending-" + tag}]
    cutoff = now - timedelta(days=days)
    if accepted and not any(snapshot_time(item) >= cutoff for item in accepted):
        raise RuntimeError(f"No fresh accepted {tag} snapshot; withholding expiry of the last recovery point")
    if not accepted:
        return []
    return [item["id"] for item in accepted + pending if snapshot_time(item) < cutoff]


def retention(config, kind, apply):
    snapshots = json.loads(run_restic(config, "snapshots", "--json", output=True))
    now = datetime.now(timezone.utc)
    for tag in ("daily", "weekly"):
        days = int(config[tag + "_retention"].removesuffix("d"))
        expired = expired_ids(snapshots, tag, days, now)
        print(f"Retention {tag}: {len(expired)} snapshot(s) eligible", flush=True)
        if expired:
            args = ["forget", *expired]
            if not apply:
                args.append("--dry-run")
            run_restic(config, *args)
    if apply and kind == "weekly":
        run_restic(config, "prune")


def accept_snapshot(config, kind, snapshot_id):
    snapshots = json.loads(run_restic(config, "snapshots", "--json", output=True))
    before = next(item for item in snapshots if item["id"].startswith(snapshot_id))
    if set(before.get("tags") or []) != {"pending-" + kind}:
        raise RuntimeError("Unexpected tags on pending snapshot")
    run_restic(config, "tag", "--remove", "pending-" + kind, "--add", kind, snapshot_id)
    after = json.loads(run_restic(config, "snapshots", "--json", output=True))
    matches = [item for item in after if item.get("hostname") == before.get("hostname") and
               item["time"] == before["time"] and item["tree"] == before["tree"] and set(item.get("tags") or []) == {kind}]
    if len(matches) != 1:
        raise RuntimeError("Accepted snapshot identity was not confirmed")
    return matches[0]["id"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=("daily", "weekly"))
    parser.add_argument("--verify", action="store_true", help="Fully read encrypted repository and prove targeted restore")
    parser.add_argument("--apply-retention", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    config = json.loads(CONFIG.read_text())
    state = Path(config["state"])
    state.mkdir(mode=0o700, exist_ok=True)
    os.chmod(state, 0o700)
    import fcntl
    lock = (state / "backup.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    snapshots = json.loads(run_restic(config, "snapshots", "--json", output=True))
    now = datetime.now(timezone.utc)
    kind = args.kind or select_kind(now, snapshots)
    sources = [Path(p) for p in config["daily"] + (config["weekly"] if kind == "weekly" else [])]
    exclude = [Path(p) for p in config["excludes"] + (config["daily_excludes"] if kind == "daily" else [])]
    if not all(path.exists() for path in sources):
        raise RuntimeError("Required server source is absent")
    stage = state / "bundle"
    if stage.exists():
        if stage.is_symlink() or stage.resolve().parent != state.resolve():
            raise RuntimeError("Unsafe recovery staging directory")
        shutil.rmtree(stage)
    stage.mkdir(mode=0o700)
    try:
        sqlite, skipped = stage_sqlite(sqlite_files(sources, exclude), stage)
        (stage / "sqlite-map.json").write_text(json.dumps(sqlite, indent=2) + "\n")
        (stage / "installed-packages.txt").write_bytes(subprocess.check_output(["dpkg-query", "-W", "-f=${Package}\t${Version}\n"]))
        (stage / "systemd-enabled.txt").write_bytes(subprocess.check_output(["systemctl", "list-unit-files", "--state=enabled", "--no-pager"]))
        patterns = [str(p) for p in exclude] + skipped
        # Escape glob metacharacters for literal paths in restic's exclude list.
        patterns = [pattern.replace("[", "[[]").replace("?", "[?]").replace("*", "[*]") for pattern in patterns]
        excludes_file = state / "excludes.txt"
        excludes_file.write_text("\n".join(patterns) + "\n")
        output = run_restic(config, "backup", "--json", "--host", "edabalans-prod", "--tag", "pending-" + kind, "--one-file-system", "--exclude-caches", "--exclude-file", str(excludes_file), *map(str, sources), str(stage), output=True)
        summary = next(json.loads(line) for line in output.splitlines()[::-1] if json.loads(line).get("message_type") == "summary")
        snapshot_id = summary["snapshot_id"]
        # Never back up the password that protects this repository.
        listing = run_restic(config, "ls", snapshot_id, "--json", output=True)
        if any(json.loads(line).get("path") == config["password_file"] for line in listing.splitlines()):
            raise RuntimeError("Repository password unexpectedly included in encrypted snapshot")
        if args.verify:
            run_restic(config, "check", "--read-data")
            restored = run_restic(config, "dump", snapshot_id, str(stage / "installed-packages.txt"), output=True)
            if restored != (stage / "installed-packages.txt").read_bytes():
                raise RuntimeError("Targeted encrypted restore did not match")
            if sqlite:
                selected = stage / min(sqlite, key=lambda item: item["bytes"])["snapshot"]
                with tempfile.TemporaryDirectory(prefix="restore-", dir=state) as directory:
                    test = Path(directory) / "database.sqlite"
                    test.write_bytes(run_restic(config, "dump", snapshot_id, str(selected), output=True))
                    if test.read_bytes() != selected.read_bytes():
                        raise RuntimeError("Restored SQLite bytes differ")
                    with sqlite3.connect(test.as_uri() + "?mode=ro", uri=True) as db:
                        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                            raise RuntimeError("Restored SQLite failed quick_check")
            print("Encrypted repository full read and targeted restore verified", flush=True)
        elif kind == "weekly":
            run_restic(config, "check", "--read-data-subset=5%")
        snapshot_id = accept_snapshot(config, kind, snapshot_id)
        print(json.dumps({"kind": kind, "snapshot_id": snapshot_id, "files_new": summary.get("files_new"), "files_changed": summary.get("files_changed"),
                          "data_added": summary.get("data_added"), "total_bytes": summary.get("total_bytes_processed"), "sqlite_snapshots": len(sqlite)}), flush=True)
        retention(config, kind, args.apply_retention)
    finally:
        shutil.rmtree(stage)
        lock.close()


if __name__ == "__main__":
    main()
