"""Encrypted off-host copies: one OpenPGP file per backup, readable only with the private key."""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

NAME_FORMAT = "crm-backup-%Y%m%dT%H%M%SZ.tar.gpg"
NAME_PATTERN = re.compile(r"crm-backup-\d{8}T\d{6}Z\.tar\.gpg")
MINIMUM_COPIES = 3
README = """CRM and n8n encrypted backups
=============================

Each crm-backup-<UTC time>.tar.gpg holds a PostgreSQL dump, the n8n database,
the n8n encryption key and manifest.json with SHA-256 checksums.

They open only with the private key kept outside this computer and OneDrive.
Key fingerprint: {fingerprint}

With the project: python scripts/restore_offsite_backup.py --key KEY.asc --archive FILE --output NEW_FOLDER
With GnuPG only:  gpg --import KEY.asc
                  gpg --output backup.tar --decrypt FILE
                  tar -xf backup.tar

Never store the private key in this folder.
"""


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def find_gpg(configured=None):
    for candidate in (
        configured,
        shutil.which("gpg"),
        r"C:\Program Files\Git\usr\bin\gpg.exe",
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError("gpg not found. Install Git for Windows or GnuPG.")


@contextmanager
def keyring(gpg):
    """Temporary GnuPG home, so the user's own keyring is never read or changed."""
    home = Path(tempfile.mkdtemp(prefix="crm-gpg-"))
    location = home.as_posix()
    if Path(gpg).parent.as_posix().lower().endswith("/usr/bin") and home.drive:
        # Git for Windows' gpg only understands /c/... for its home directory.
        location = "/" + home.drive[0].lower() + location[2:]
    base = [gpg, "--batch", "--yes", "--no-options", "--homedir", location]
    try:
        yield home, base
    finally:
        subprocess.run(
            [
                str(Path(gpg).with_name("gpgconf" + Path(gpg).suffix)),
                "--homedir",
                location,
                "--kill",
                "all",
            ],
            capture_output=True,
            timeout=30,
        )
        for _ in range(10):
            shutil.rmtree(home, ignore_errors=True)
            if not home.exists():
                break
            time.sleep(0.3)


def import_key(base, key_file):
    """Import one key and return its fingerprint."""
    subprocess.run(
        [*base, "--import"],
        input=Path(key_file).read_bytes(),
        capture_output=True,
        timeout=60,
        check=True,
    )
    listing = subprocess.run(
        [*base, "--with-colons", "--list-keys"],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    fingerprints = [
        line.split(":")[9]
        for line in listing.stdout.splitlines()
        if line.startswith("fpr:")
    ]
    if not fingerprints:
        raise RuntimeError("The key file holds no usable key.")
    return fingerprints[0]


def encrypt(files, public_key, output, gpg):
    """Stream {archive name: path} plus a manifest through gpg; returns the key fingerprint."""
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "files": {name: sha256(path) for name, path in files.items()},
    }
    with keyring(gpg) as (home, base):
        fingerprint = import_key(base, public_key)
        with (
            Path(output).open("wb") as target,
            (home / "errors.txt").open("wb") as errors,
        ):
            process = subprocess.Popen(
                [
                    *base,
                    "--trust-model",
                    "always",
                    "--recipient",
                    fingerprint,
                    "--encrypt",
                ],
                stdin=subprocess.PIPE,
                stdout=target,
                stderr=errors,
            )
            try:
                with tarfile.open(fileobj=process.stdin, mode="w|") as archive:
                    content = json.dumps(manifest, indent=2).encode()
                    entry = tarfile.TarInfo("manifest.json")
                    entry.size = len(content)
                    archive.addfile(entry, io.BytesIO(content))
                    for name, path in files.items():
                        archive.add(path, arcname=name, recursive=False)
                process.stdin.close()
                if process.wait(timeout=600):
                    raise RuntimeError("Encryption failed.")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    return fingerprint


def decrypt(archive, private_key, directory, gpg):
    """Decrypt into directory and check every file against the manifest."""
    directory = Path(directory)
    with keyring(gpg) as (home, base):
        import_key(base, private_key)
        plain = home / "backup.tar"
        with Path(archive).open("rb") as source, plain.open("wb") as target:
            result = subprocess.run(
                [*base, "--decrypt"],
                stdin=source,
                stdout=target,
                stderr=subprocess.PIPE,
                timeout=600,
            )
        # gpg can emit data before it detects damage, so nothing is used unless it succeeded.
        if result.returncode:
            raise RuntimeError("Decryption failed: wrong key or damaged file.")
        with tarfile.open(plain) as bundle:
            manifest = json.load(bundle.extractfile("manifest.json"))
            for name, expected in manifest["files"].items():
                if not re.fullmatch(r"[a-z0-9-]+(/[a-z0-9-]+)?(\.[a-z0-9]+)*", name):
                    raise RuntimeError("Unexpected file name in backup.")
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(name) as source, path.open("wb") as target:
                    shutil.copyfileobj(source, target)
                if sha256(path) != expected:
                    raise RuntimeError("Checksum mismatch: " + name)
    return manifest


def copies(directory):
    """Our own backup files with the time in their name, oldest first."""
    return sorted(
        (datetime.strptime(path.name, NAME_FORMAT).replace(tzinfo=timezone.utc), path)
        for path in Path(directory).iterdir()
        if NAME_PATTERN.fullmatch(path.name)
    )


def expired(found, days, now):
    """Entries of a (time, item) list older than the limit; the last few always stay."""
    return [
        item
        for saved, item in sorted(found)[:-MINIMUM_COPIES]
        if saved < now - timedelta(days=days)
    ]


def prune(directory, days, now):
    old = expired(copies(directory), days, now)
    for path in old:
        path.unlink()
    return len(old)


def find_rclone(configured=None):
    installed = (
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "rclone" / "rclone.exe"
    )
    for candidate in (configured, shutil.which("rclone"), installed):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError("rclone not found.")


def run_rclone(rclone, *args):
    result = subprocess.run(
        [rclone, *args, "--retries", "3", "--contimeout", "20s"],
        capture_output=True,
        timeout=600,
    )
    if result.returncode:
        raise RuntimeError("rclone " + args[0] + " failed.")
    return result.stdout


def cloud_hashes(rclone, location):
    listing = json.loads(
        run_rclone(
            rclone,
            "lsjson",
            location,
            "--files-only",
            "--hash",
            "--hash-type",
            "quickxor",
        )
    )
    return {
        item["Name"]: (item["Size"], (item.get("Hashes") or {}).get("quickxor"))
        for item in listing
    }


def upload(directory, remote, rclone, days, now):
    """Copy missing files, compare the cloud's own hashes with ours, then drop expired cloud copies."""
    run_rclone(
        rclone,
        "copy",
        str(directory),
        remote,
        "--include",
        "crm-backup-*.tar.gpg",
        "--include",
        "README.txt",
    )
    local, cloud = cloud_hashes(rclone, str(directory)), cloud_hashes(rclone, remote)
    names = [path.name for _, path in copies(directory)]
    if not names or any(
        not local[name][1] or cloud.get(name) != local[name] for name in names
    ):
        raise RuntimeError("The cloud copy differs from the local file.")
    stored = [
        (datetime.strptime(name, NAME_FORMAT).replace(tzinfo=timezone.utc), name)
        for name in cloud
        if NAME_PATTERN.fullmatch(name)
    ]
    old = expired(stored, days, now)
    for name in old:
        run_rclone(rclone, "deletefile", remote.rstrip("/") + "/" + name)
    return {
        "last_uploaded_at": max(stored)[0].isoformat(),
        "cloud_copies": len(stored) - len(old),
    }


def store(files, directory, public_key, gpg, days, temporary_directory):
    """Encrypt, verify the stored bytes, then drop expired copies."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    destination = directory / now.strftime(NAME_FORMAT)
    temporary = Path(temporary_directory) / ("offsite-" + uuid4().hex + ".partial")
    try:
        fingerprint = encrypt(files, public_key, temporary, gpg)
        checksum = sha256(temporary)
        shutil.move(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    if sha256(destination) != checksum:
        raise RuntimeError("The stored copy differs from the encrypted file.")
    readme = directory / "README.txt"
    text = README.format(fingerprint=fingerprint)
    if not readme.exists() or readme.read_text(encoding="utf-8") != text:
        readme.write_text(text, encoding="utf-8")
    removed = prune(directory, days, now)
    return {
        "status": "success",
        "at": now.isoformat(),
        "archive_path": str(destination),
        "sha256": checksum,
        "key_fingerprint": fingerprint,
        "copies": len(copies(directory)),
        "removed": removed,
    }
