import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import offsite_backup as offsite
import run_local_backup
from app.operations_monitor import probe_backup

try:
    GPG = offsite.find_gpg()
except RuntimeError:
    GPG = None
needs_gpg = pytest.mark.skipif(GPG is None, reason="gpg is not installed")


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    folder = tmp_path_factory.mktemp("keys")
    for name in ("right", "wrong"):
        with offsite.keyring(GPG) as (_, base):
            subprocess.run(
                [
                    *base,
                    "--passphrase",
                    "",
                    "--quick-gen-key",
                    "test " + name,
                    "default",
                    "default",
                    "never",
                ],
                check=True,
                capture_output=True,
            )
            for kind, option in (
                ("public", "--export"),
                ("private", "--export-secret-keys"),
            ):
                (folder / f"{name}-{kind}").write_bytes(
                    subprocess.run(
                        [*base, "--armor", option], check=True, capture_output=True
                    ).stdout
                )
    return folder


@pytest.fixture
def sources(tmp_path):
    folder = tmp_path / "sources"
    folder.mkdir()
    for name in ("dump", "db", "config"):
        (folder / name).write_bytes(b"PLAINTEXT-MARKER " + name.encode() * 5000)
    return {
        "postgres.dump": folder / "dump",
        "n8n/database.sqlite.gz": folder / "db",
        "n8n/config": folder / "config",
    }


@pytest.fixture
def stored(tmp_path, keys, sources):
    return offsite.store(
        sources, tmp_path / "cloud", keys / "right-public", GPG, 30, tmp_path
    )


@needs_gpg
def test_stored_copy_is_encrypted_and_restores_identically(
    tmp_path, keys, sources, stored
):
    archive = Path(stored["archive_path"])
    assert b"PLAINTEXT-MARKER" not in archive.read_bytes()
    assert not list(tmp_path.glob("*.partial"))
    offsite.decrypt(archive, keys / "right-private", tmp_path / "out", GPG)
    for name, path in sources.items():
        assert (tmp_path / "out" / name).read_bytes() == path.read_bytes()


@needs_gpg
@pytest.mark.parametrize(
    "key, damage",
    [("wrong-private", False), ("right-public", False), ("right-private", True)],
)
def test_wrong_key_or_damaged_copy_is_refused(tmp_path, keys, stored, key, damage):
    archive = Path(stored["archive_path"])
    if damage:
        content = bytearray(archive.read_bytes())
        content[len(content) // 2] ^= 1
        archive.write_bytes(content)
    with pytest.raises(RuntimeError, match="Decryption failed"):
        offsite.decrypt(archive, keys / key, tmp_path / "out", GPG)
    assert not (tmp_path / "out").exists()


def test_prune_removes_only_expired_backup_files(tmp_path):
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    for age in (0, 1, 29, 30, 31, 200):
        (tmp_path / (now - timedelta(days=age)).strftime(offsite.NAME_FORMAT)).touch()
    (tmp_path / "my-photo.jpg").touch()
    (tmp_path / "crm-backup-old.tar.gpg").touch()
    assert offsite.prune(tmp_path, 30, now) == 2
    assert len(offsite.copies(tmp_path)) == 4
    assert (tmp_path / "my-photo.jpg").exists() and (
        tmp_path / "crm-backup-old.tar.gpg"
    ).exists()


def test_prune_keeps_the_last_copies_even_when_all_are_old(tmp_path):
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    for age in range(100, 105):
        (tmp_path / (now - timedelta(days=age)).strftime(offsite.NAME_FORMAT)).touch()
    offsite.prune(tmp_path, 30, now)
    assert len(offsite.copies(tmp_path)) == offsite.MINIMUM_COPIES


def test_failed_encryption_deletes_nothing(tmp_path, sources, monkeypatch):
    old = tmp_path / "cloud"
    old.mkdir()
    for day in range(1, 7):
        (old / f"crm-backup-2020010{day}T000000Z.tar.gpg").touch()
    monkeypatch.setattr(
        offsite, "encrypt", lambda *_: (_ for _ in ()).throw(RuntimeError("gpg"))
    )
    with pytest.raises(RuntimeError):
        offsite.store(sources, old, "key", "gpg", 30, tmp_path)
    assert len(offsite.copies(old)) == 6


def test_changed_local_archive_is_not_sent(tmp_path):
    archive = tmp_path / "a.dump"
    archive.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="changed"):
        run_local_backup.backup_offsite(
            {}, {"archive_path": str(archive), "sha256": "0" * 64}, tmp_path
        )


@pytest.mark.parametrize(
    "status, uploaded_hours_ago, expected",
    [
        ("success", 1, (True, "recent_verified_local_backup")),
        ("success", 48, (True, "recent_verified_local_backup")),
        ("success", 72, (False, "offsite_not_uploaded")),
        ("success", None, (False, "offsite_not_uploaded")),
        ("failed", 1, (False, "offsite_backup_failed")),
    ],
)
def test_monitor_reports_offsite_problems(
    tmp_path, status, uploaded_hours_ago, expected
):
    now = datetime.now(timezone.utc)
    uploaded = (
        None
        if uploaded_hours_ago is None
        else (now - timedelta(hours=uploaded_hours_ago)).isoformat()
    )
    path = tmp_path / "status.json"
    path.write_text(
        json.dumps(
            {
                "last_run_status": "success",
                "last_success_at": now.isoformat(),
                "offsite": {"status": status, "last_uploaded_at": uploaded},
            }
        ),
        encoding="utf-8",
    )
    assert probe_backup(path) == expected


class FakeCloud:
    """Stands in for rclone: local folder listings are real, the remote is a dict."""

    def __init__(self, files, corrupt=()):
        self.files, self.corrupt, self.deleted = dict.fromkeys(files, b""), corrupt, []

    def __call__(self, rclone, action, location, *args):
        if action == "copy":
            for path in Path(location).iterdir():
                self.files[path.name] = (
                    b"damaged" if path.name in self.corrupt else path.read_bytes()
                )
        elif action == "deletefile":
            name = location.rsplit("/", 1)[1]
            self.deleted.append(name)
            del self.files[name]
        else:
            found = (
                self.files
                if location == "cloud:x"
                else {p.name: p.read_bytes() for p in Path(location).iterdir()}
            )
            return json.dumps(
                [
                    {"Name": n, "Size": len(c), "Hashes": {"quickxor": c.hex() or "0"}}
                    for n, c in found.items()
                ]
            )


NOW = datetime(2026, 12, 27, 19, 0, tzinfo=timezone.utc)


def names(*ages):
    return [(NOW - timedelta(days=age)).strftime(offsite.NAME_FORMAT) for age in ages]


def test_upload_verifies_hashes_then_removes_only_expired_cloud_copies(
    tmp_path, monkeypatch
):
    (tmp_path / names(0)[0]).write_bytes(b"new")
    cloud = FakeCloud([*names(1, 2, 31, 40), "photo.jpg"])
    monkeypatch.setattr(offsite, "run_rclone", cloud)
    result = offsite.upload(tmp_path, "cloud:x", "rclone", 30, NOW)
    assert result == {"last_uploaded_at": NOW.isoformat(), "cloud_copies": 3}
    assert sorted(cloud.deleted) == sorted(names(31, 40)) and "photo.jpg" in cloud.files


def test_damaged_cloud_copy_is_reported_and_deletes_nothing(tmp_path, monkeypatch):
    (tmp_path / names(0)[0]).write_bytes(b"new")
    cloud = FakeCloud(names(1, 2, 31, 40), corrupt=names(0))
    monkeypatch.setattr(offsite, "run_rclone", cloud)
    with pytest.raises(RuntimeError, match="differs"):
        offsite.upload(tmp_path, "cloud:x", "rclone", 30, NOW)
    assert not cloud.deleted
