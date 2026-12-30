"""Decrypt an off-host backup and prove it restores, in containers with no network.

Without --output nothing is kept. With --output the decrypted files are written to a new folder.
"""

import argparse
import gzip
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parent))
from offsite_backup import (
    NAME_PATTERN,
    cloud_hashes,
    copies,
    decrypt,
    find_gpg,
    find_rclone,
    run_rclone,
)

ROOT = Path(__file__).resolve().parents[1]
COUNTS = (
    "select table_name||' '||(xpath('/row/c/text()',query_to_xml('select count(*) as c from public.'"
    "||quote_ident(table_name),false,true,'')))[1]::text from information_schema.tables "
    "where table_schema='public' order by 1"
)


def docker(*args, check=True):
    result = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if check and result.returncode:
        raise RuntimeError(
            "docker " + args[0] + " failed: " + result.stderr.strip()[-300:]
        )
    return result.stdout.strip()


def wait_for(action, message, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if action():
            return
        time.sleep(1)
    raise RuntimeError(message)


def check_postgres(dump, image):
    name = "crm-restore-drill-db-" + uuid4().hex[:8]
    docker(
        "run",
        "-d",
        "--name",
        name,
        "--network",
        "none",
        "--tmpfs",
        "/var/lib/postgresql/data",
        "-e",
        "POSTGRES_HOST_AUTH_METHOD=trust",
        image,
    )
    try:
        # TCP answers only after the image's temporary initialisation server has stopped.
        wait_for(
            lambda: (
                "accepting"
                in docker(
                    "exec",
                    name,
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "postgres",
                    check=False,
                )
            ),
            "PostgreSQL did not start.",
        )
        docker("cp", str(dump), name + ":/tmp/backup.dump")
        docker("exec", name, "createdb", "-U", "postgres", "crm_restore_drill")
        docker(
            "exec",
            name,
            "pg_restore",
            "-U",
            "postgres",
            "-d",
            "crm_restore_drill",
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            "/tmp/backup.dump",
        )
        return dict(
            line.split(" ")
            for line in docker(
                "exec",
                name,
                "psql",
                "-U",
                "postgres",
                "-d",
                "crm_restore_drill",
                "-tAc",
                COUNTS,
            ).splitlines()
        )
    finally:
        docker("rm", "-f", "-v", name, check=False)


def check_n8n(directory, image, work):
    """Start n8n on the restored files with every workflow switched off and decrypt its credentials."""
    data = Path(work) / "n8n-data"
    data.mkdir()
    shutil.copy(directory / "config", data / "config")
    with (
        gzip.open(directory / "database.sqlite.gz") as source,
        (data / "database.sqlite").open("wb") as target,
    ):
        shutil.copyfileobj(source, target)
    connection = sqlite3.connect(data / "database.sqlite")
    try:
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("The n8n database is damaged.")
        connection.execute("UPDATE workflow_entity SET active=0")
        connection.commit()
        workflows, credentials = (
            connection.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            for table in ("workflow_entity", "credentials_entity")
        )
    finally:
        connection.close()
    name = "crm-restore-drill-n8n-" + uuid4().hex[:8]
    docker("create", "--name", name, "--network", "none", image)
    try:
        docker("cp", str(data) + "/.", name + ":/home/node/.n8n")
        docker("start", name)
        docker("exec", "-u", "0", name, "chown", "-R", "node:node", "/home/node/.n8n")
        docker("restart", name)
        wait_for(
            lambda: (
                "ok"
                in docker(
                    "exec",
                    name,
                    "wget",
                    "-qO-",
                    "http://127.0.0.1:5678/healthz/readiness",
                    check=False,
                )
            ),
            "n8n did not start.",
        )
        if credentials:
            # Stays inside the container; only the number of readable credentials comes out.
            docker(
                "exec",
                name,
                "n8n",
                "export:credentials",
                "--all",
                "--decrypted",
                "--output=/tmp/credentials.json",
            )
            readable = int(
                docker(
                    "exec",
                    name,
                    "node",
                    "-e",
                    "console.log(JSON.parse(require('fs').readFileSync('/tmp/credentials.json')).filter(c=>c.data&&typeof c.data==='object').length)",
                )
            )
            if readable != credentials:
                raise RuntimeError("n8n credentials could not be decrypted.")
        return {"workflows": workflows, "credentials_decrypted": credentials}
    finally:
        docker("rm", "-f", "-v", name, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--key", required=True, help="private key file, for example on a USB drive"
    )
    parser.add_argument("--archive", help="default: the newest local encrypted copy")
    parser.add_argument(
        "--from-cloud",
        action="store_true",
        help="download the newest cloud copy and test that",
    )
    parser.add_argument("--output", help="new folder for the decrypted files")
    parser.add_argument("--postgres-image", default="postgres:16")
    parser.add_argument("--n8n-image", default="n8nio/n8n:latest")
    parser.add_argument("--env-file", default=".env.backup")
    args = parser.parse_args()
    config = dotenv_values(ROOT / args.env_file)
    if args.output and Path(args.output).exists():
        raise RuntimeError("--output must be a new folder.")
    work = tempfile.mkdtemp(prefix="crm-restore-")
    try:
        if args.from_cloud:
            rclone, remote = (
                find_rclone(config.get("BACKUP_RCLONE")),
                config["BACKUP_RCLONE_REMOTE"].rstrip("/"),
            )
            archive = Path(work) / max(
                name
                for name in cloud_hashes(rclone, remote)
                if NAME_PATTERN.fullmatch(name)
            )
            run_rclone(rclone, "copyto", remote + "/" + archive.name, str(archive))
            print("Downloaded from", remote)
        else:
            archive = (
                Path(args.archive)
                if args.archive
                else copies(ROOT / config["BACKUP_OFFSITE_DIRECTORY"])[-1][1]
            )
        files = Path(work) / "files"
        manifest = decrypt(archive, args.key, files, find_gpg(config.get("BACKUP_GPG")))
        print(
            "Decrypted",
            archive.name,
            "- checksums match for",
            len(manifest["files"]),
            "files",
        )
        print(
            "PostgreSQL restored:",
            json.dumps(check_postgres(files / "postgres.dump", args.postgres_image)),
        )
        if (files / "n8n").exists():
            print(
                "n8n restored:",
                json.dumps(check_n8n(files / "n8n", args.n8n_image, work)),
            )
        else:
            print("WARNING: this backup contains no n8n copy.")
        if args.output:
            shutil.copytree(files, args.output)
            print("Decrypted files written to", args.output)
        print("RESTORE CHECK PASSED")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
    except (
        RuntimeError,
        OSError,
        KeyError,
        IndexError,
        ValueError,
        subprocess.SubprocessError,
    ) as error:
        print("RESTORE CHECK FAILED:", error, file=sys.stderr)
        raise SystemExit(1)
