#!/usr/bin/env python3
"""One server-owned, verifiable daily point; Sundays include the weekly set."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from zoneinfo import ZoneInfo

BUCKET = "edabalans-postgres-backups-ajessi9majsb7glatojn"
SCRIPTS = Path(__file__).resolve().parent
STATE = Path("/var/lib/edabalans-site-recovery")
ROOT = Path("/opt/edabalans")


def aws(*args, work=None):
    command = ["docker", "run", "--rm", "-e", "AWS_ACCESS_KEY_ID", "-e", "AWS_SECRET_ACCESS_KEY", "-e", "AWS_DEFAULT_REGION"]
    if work:
        command += ["-v", f"{work}:/backup"]
    command += ["amazon/aws-cli:latest", "--endpoint-url", os.environ["S3_ENDPOINT"], *args]
    return subprocess.check_output(command)


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def get(key, path, work):
    aws("s3", "cp", f"s3://{BUCKET}/{key}", "/backup/" + path.name, "--only-show-errors", work=work)


def put_verified(key, path, work):
    checksum = sha(path)
    aws("s3", "cp", "/backup/" + path.name, f"s3://{BUCKET}/{key}", "--storage-class", "STANDARD_IA", "--metadata", f"sha256={checksum}", "--only-show-errors", work=work)
    downloaded = work / "verify-download"
    get(key, downloaded, work)
    if sha(downloaded) != checksum or downloaded.stat().st_size != path.stat().st_size:
        raise ValueError(f"Cloud checksum mismatch: {key}")
    downloaded.unlink()
    return {"key": key, "sha256": checksum, "bytes": path.stat().st_size}


def list_objects(prefix):
    return json.loads(aws("s3api", "list-objects-v2", "--bucket", BUCKET, "--prefix", prefix, "--output", "json")).get("Contents", [])


def run_site(mode):
    output = subprocess.check_output(["python3", str(SCRIPTS / "backup-site-recovery.py"), mode], text=True)
    objects = [json.loads(line.removeprefix("POINT_OBJECT ")) for line in output.splitlines() if line.startswith("POINT_OBJECT ")]
    expected = {"daily", "skills"} if mode == "daily" else {"weekly", "published-images"}
    if {entry["role"] for entry in objects} != expected:
        raise RuntimeError(f"Incomplete site recovery: {mode}")
    return objects


def database_records(prefix, work, empty):
    objects = list_objects(prefix + "/")
    keys = {item["Key"]: item for item in objects}
    records = []
    for key in sorted(keys):
        if key.endswith(".sha256"):
            continue
        if key + ".sha256" not in keys:
            raise RuntimeError(f"Missing checksum for {key}")
        data = work / "db-download"
        checksum = work / "db-checksum"
        get(key, data, work)
        get(key + ".sha256", checksum, work)
        expected = checksum.read_text().split()[0]
        if sha(data) != expected or data.stat().st_size != keys[key]["Size"]:
            raise RuntimeError(f"Invalid cloud content: {key}")
        if keys[key].get("StorageClass") not in {"COLD", "STANDARD_IA", "NEARLINE"}:
            raise RuntimeError(f"Incorrect cloud class: {key}")
        records.append({"key": key, "sha256": expected, "bytes": data.stat().st_size})
        data.unlink()
        checksum.unlink()
    names = [entry["key"].rsplit("/", 1)[-1] for entry in records]
    for required in ("edabalans-", "nocodb_meta-", "timeboard-", "client-diary-shares-"):
        expected = 0 if required == "timeboard-" and "timeboard" in empty else 1
        if sum(name.startswith(required) for name in names) != expected:
            raise RuntimeError(f"Missing or ambiguous backup: {required}")
    return records


def store_git_bundle(bundle, work):
    checksum = sha(bundle)
    key = f"server-points/objects/git/{checksum}.bundle"
    current = list_objects(key)
    if current and current[0]["Key"] == key:
        head = json.loads(aws("s3api", "head-object", "--bucket", BUCKET, "--key", key, "--output", "json"))
        if head.get("ContentLength") == bundle.stat().st_size and head.get("Metadata", {}).get("sha256") == checksum:
            return {"key": key, "sha256": checksum, "bytes": bundle.stat().st_size, "role": "github-mirror"}
    record = put_verified(key, bundle, work)
    record["role"] = "github-mirror"
    return record


def unused_old_objects(point_objects, manifest_keys, referenced, now):
    if not manifest_keys:
        raise ValueError("No complete point manifests; refusing to remove shared objects")
    cutoff = now - timedelta(days=90)
    return [entry["Key"] for entry in point_objects if entry["Key"] not in referenced and
            datetime.fromisoformat(entry["LastModified"].replace("Z", "+00:00")) < cutoff]


def prune_shared(now, work):
    point_entries = list_objects("server-points/daily/") + list_objects("server-points/weekly/")
    manifest_keys = [entry["Key"] for entry in point_entries if entry["Key"].endswith("/manifest.json")]
    referenced = set()
    for key in manifest_keys:
        local = work / "retained-manifest.json"
        get(key, local, work)
        manifest = json.loads(local.read_text())
        if manifest.get("schema") != 1 or not manifest.get("objects"):
            raise ValueError(f"Unrecognized manifest: {key}")
        referenced.update(entry["key"] for entry in manifest["objects"])
    shared = list_objects("server-points/objects/")
    for key in unused_old_objects(shared, manifest_keys, referenced, now):
        aws("s3api", "delete-object", "--bucket", BUCKET, "--key", key)
        print("Expired unreferenced backup object", key, flush=True)


def choose_kind(now, weekly_keys):
    local = now.astimezone(ZoneInfo("Europe/Moscow"))
    sunday = local.date() - timedelta(days=(local.weekday() + 1) % 7)
    if local.weekday() == 6:
        return "weekly"
    for key in weekly_keys:
        if not key.endswith("/manifest.json"):
            continue
        stamp = key.split("/")[2]
        date = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if date.astimezone(ZoneInfo("Europe/Moscow")).date() >= sunday:
            return "daily"
    return "weekly"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=("daily", "weekly"))
    parser.add_argument("--prune-shared", action="store_true", help="Expire old unreferenced objects after verified point")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    for target, source in (("AWS_ACCESS_KEY_ID", "S3_ACCESS_KEY_ID"), ("AWS_SECRET_ACCESS_KEY", "S3_SECRET_ACCESS_KEY"), ("AWS_DEFAULT_REGION", "S3_REGION")):
        os.environ[target] = os.environ[source]
    kind = args.kind or choose_kind(now, [item["Key"] for item in list_objects("server-points/weekly/")])
    prefix = f"server-points/{kind}/{now:%Y%m%dT%H%M%SZ}"
    os.environ["EDABALANS_BACKUP_POINT"] = prefix
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="point-", dir=STATE) as folder:
        work = Path(folder)
        output = subprocess.check_output(["bash", str(SCRIPTS / "backup-postgres.sh")], text=True)
        print(output, end="", flush=True)
        empty = ["timeboard"] if "POINT_EMPTY timeboard" in output.splitlines() else []
        records = database_records(prefix, work, empty)
        records.extend(run_site("daily"))
        if kind == "weekly":
            records.extend(run_site("weekly"))
            # A separate mirror is independent of the production checkout's stale remote refs.
            mirror = STATE / "github-edabalans.git"
            if not mirror.exists():
                origin = subprocess.check_output(["git", "-C", str(ROOT), "remote", "get-url", "origin"], text=True).strip()
                staged_mirror = work / "github-mirror.git"
                subprocess.run(["git", "-c", "http.version=HTTP/1.1", "clone", "--mirror", "--quiet", origin, str(staged_mirror)], check=True)
                staged_mirror.rename(mirror)
            else:
                subprocess.run(["git", "-c", "http.version=HTTP/1.1", "-C", str(mirror), "remote", "update", "--prune"], check=True)
            bundle = work / "edabalans.git.bundle"
            subprocess.run(["git", "-C", str(mirror), "bundle", "create", str(bundle), "--all"], check=True)
            subprocess.run(["git", "-C", str(mirror), "bundle", "verify", str(bundle)], check=True, stdout=subprocess.DEVNULL)
            records.append(store_git_bundle(bundle, work))
        manifest = {"schema": 1, "kind": kind, "created_utc": now.isoformat(), "retention_days": 90 if kind == "weekly" else 30,
                    "commit": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(), "objects": records, "empty": empty}
        local = work / "manifest.json"
        local.write_text(json.dumps(manifest, indent=2) + "\n")
        put_verified(prefix + "/manifest.json", local, work)
        print("Verified complete backup point", prefix, flush=True)
        if args.prune_shared:
            prune_shared(now, work)


if __name__ == "__main__":
    main()
