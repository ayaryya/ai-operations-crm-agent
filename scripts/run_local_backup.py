"""Scheduled PostgreSQL backup, independent of Codex or PowerShell executable versions."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def exclusive_lock(path):
    with path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def save_status(path, record):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temporary.replace(path)


def command(args):
    result = subprocess.run(args, capture_output=True, timeout=900)
    if result.returncode:
        raise RuntimeError("Backup command failed; check Docker/database availability.")


def backup(config):
    container, database, user = (
        config[k] for k in ("BACKUP_CONTAINER", "BACKUP_DATABASE", "BACKUP_USER")
    )
    if not all(re.fullmatch("[a-zA-Z0-9_-]+", v) for v in (container, database, user)):
        raise ValueError("Invalid backup database/container identifier")
    directory = (ROOT / config.get("BACKUP_DIRECTORY", "backups/scheduled")).resolve()
    state_dir = (
        ROOT / config.get("BACKUP_STATUS_DIRECTORY", "data/backup-status")
    ).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    status_path = state_dir / "status.json"
    with exclusive_lock(state_dir / "backup.lock"):
        previous = {}
        try:
            previous = json.loads(status_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            pass
        identifier = uuid4().hex
        remote = "/tmp/crm-backup-" + identifier + ".dump"
        destination = directory / (database + "-" + identifier + ".dump")
        try:
            command(
                [
                    "docker",
                    "exec",
                    container,
                    "pg_dump",
                    "--username=" + user,
                    "--dbname=" + database,
                    "--format=custom",
                    "--no-owner",
                    "--no-acl",
                    "--file=" + remote,
                ]
            )
            command(["docker", "exec", container, "pg_restore", "--list", remote])
            command(["docker", "cp", container + ":" + remote, str(destination)])
            digest = hashlib.sha256()
            with destination.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
            checksum = digest.hexdigest().upper()
            Path(str(destination) + ".sha256").write_text(
                checksum + "\n", encoding="ascii"
            )
            now = datetime.now(timezone.utc).isoformat()
            save_status(
                status_path,
                {
                    "last_run_status": "success",
                    "last_run_at": now,
                    "last_success_at": now,
                    "archive_path": str(destination),
                    "sha256": checksum,
                },
            )
            print(
                "Local database backup completed; archive listing and SHA-256 recorded."
            )
        except Exception:
            save_status(
                status_path,
                {
                    "last_run_status": "failed",
                    "last_run_at": datetime.now(timezone.utc).isoformat(),
                    "last_success_at": previous.get("last_success_at"),
                    "error": "Backup failed; inspect Docker availability and task result.",
                },
            )
            raise
        finally:
            subprocess.run(
                ["docker", "exec", container, "rm", "-f", "--", remote],
                capture_output=True,
                timeout=30,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", default=".env.backup")
    args = parser.parse_args()
    try:
        backup(dotenv_values(ROOT / args.env_file))
    except Exception:
        print(
            "Local database backup failed. Check configuration, Docker and status.json.",
            file=sys.stderr,
        )
        raise SystemExit(1)
