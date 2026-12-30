"""Scheduled PostgreSQL backup, independent of Codex or PowerShell executable versions."""

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent))
import offsite_backup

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


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def backup_n8n(container, directory):
    """Consistent copy of a running n8n's SQLite database plus its encryption key file."""
    if not re.fullmatch("[a-zA-Z0-9_-]+", container):
        raise ValueError("Invalid n8n container identifier")
    identifier = uuid4().hex
    remote = "/tmp/crm-n8n-backup-" + identifier + ".sqlite"
    target = directory / ("n8n-" + identifier)
    snapshot = target / "database.sqlite"
    script = (
        "const {DatabaseSync}=require('node:sqlite');"
        "const db=new DatabaseSync('/home/node/.n8n/database.sqlite',{readOnly:true});"
        "db.exec(\"VACUUM INTO '" + remote + "'\");db.close();"
    )
    try:
        command(["docker", "exec", container, "node", "-e", script])
        target.mkdir(parents=True)
        command(["docker", "cp", container + ":" + remote, str(snapshot)])
        command(
            [
                "docker",
                "cp",
                container + ":/home/node/.n8n/config",
                str(target / "config"),
            ]
        )
        connection = sqlite3.connect(snapshot)
        try:
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("n8n snapshot is corrupt")
            workflows = connection.execute(
                "SELECT COUNT(*) FROM workflow_entity"
            ).fetchone()[0]
        finally:
            connection.close()
        archive = target / "database.sqlite.gz"
        with snapshot.open("rb") as source, gzip.open(archive, "wb") as output:
            shutil.copyfileobj(source, output)
        snapshot.unlink()
        checksum = file_digest(archive)
        (target / "database.sqlite.gz.sha256").write_text(
            checksum + "\n", encoding="ascii"
        )
        return {
            "status": "success",
            "at": datetime.now(timezone.utc).isoformat(),
            "archive_path": str(archive),
            "sha256": checksum,
            "workflows": workflows,
        }
    finally:
        subprocess.run(
            ["docker", "exec", "-u", "0", container, "rm", "-f", "--", remote],
            capture_output=True,
            timeout=30,
        )


def backup_offsite(config, record, directory):
    """One encrypted file holding the archives this run has just verified."""
    files = {"postgres.dump": Path(record["archive_path"])}
    expected = {"postgres.dump": record["sha256"]}
    if record.get("n8n", {}).get("status") == "success":
        archive = Path(record["n8n"]["archive_path"])
        files.update(
            {
                "n8n/database.sqlite.gz": archive,
                "n8n/config": archive.with_name("config"),
            }
        )
        expected["n8n/database.sqlite.gz"] = record["n8n"]["sha256"]
    if any(file_digest(files[name]) != checksum for name, checksum in expected.items()):
        raise RuntimeError("Local archive changed")
    return offsite_backup.store(
        files,
        ROOT / config["BACKUP_OFFSITE_DIRECTORY"],
        ROOT / config["BACKUP_PUBLIC_KEY"],
        offsite_backup.find_gpg(config.get("BACKUP_GPG")),
        int(config.get("BACKUP_OFFSITE_DAYS") or 30),
        directory,
    )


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
            checksum = file_digest(destination)
            Path(str(destination) + ".sha256").write_text(
                checksum + "\n", encoding="ascii"
            )
            now = datetime.now(timezone.utc).isoformat()
            record = {
                "last_run_status": "success",
                "last_run_at": now,
                "last_success_at": now,
                "archive_path": str(destination),
                "sha256": checksum,
            }
            save_status(status_path, record)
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
        if config.get("BACKUP_N8N_CONTAINER"):
            # The database backup above stands on its own; the monitor reports this one separately.
            try:
                record["n8n"] = backup_n8n(config["BACKUP_N8N_CONTAINER"], directory)
            except Exception:
                record["n8n"] = {
                    "status": "failed",
                    "at": datetime.now(timezone.utc).isoformat(),
                }
                print(
                    "n8n backup failed. Check that the container is running.",
                    file=sys.stderr,
                )
            else:
                print("n8n backup completed; integrity check and SHA-256 recorded.")
            save_status(status_path, record)
        if config.get("BACKUP_OFFSITE_DIRECTORY"):
            uploaded = previous.get("offsite", {}).get("last_uploaded_at")
            try:
                record["offsite"] = {
                    **backup_offsite(config, record, directory),
                    "last_uploaded_at": uploaded,
                }
            except Exception:
                record["offsite"] = {
                    "status": "failed",
                    "at": datetime.now(timezone.utc).isoformat(),
                    "last_uploaded_at": uploaded,
                }
                print(
                    "Encrypted backup failed. Check the folder, public key and gpg.",
                    file=sys.stderr,
                )
            else:
                print("Encrypted copy stored and verified.")
                # A missed upload is retried by the next run; the monitor reports it after 60 hours.
                try:
                    record["offsite"].update(
                        offsite_backup.upload(
                            ROOT / config["BACKUP_OFFSITE_DIRECTORY"],
                            config["BACKUP_RCLONE_REMOTE"],
                            offsite_backup.find_rclone(config.get("BACKUP_RCLONE")),
                            int(config.get("BACKUP_OFFSITE_DAYS") or 30),
                            datetime.now(timezone.utc),
                        )
                    )
                except Exception:
                    print(
                        "Cloud upload failed. Check the internet connection, cloud space and rclone sign-in.",
                        file=sys.stderr,
                    )
                else:
                    print("Cloud copies uploaded; hashes match.")
            save_status(status_path, record)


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
