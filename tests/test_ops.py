"""Operational tests use private synthetic directories, never a market store."""

import io
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier
from zipfile import ZipFile

import pytest

from quant import stage4
from quant.ops import backup
from quant.ops.environment import check_packages, readiness
from quant.registration import DIGEST
from quant.stage4 import ledger


def test_readiness_default_is_offline(monkeypatch):
    monkeypatch.setattr(backup, "verify_inputs", lambda *_: pytest.fail("data read"))
    assert readiness()["authorization"] == "sealed"
    for changed in ({"a": "2"}, {}, {"a": "1", "extra": "1"}):
        with pytest.raises(ValueError, match="drift"):
            check_packages({"a": "1"}, changed)


def fixture_archive(tmp_path, monkeypatch):
    files = {"runs/demo.txt": sha256(b"archived").hexdigest()}
    monkeypatch.setattr(backup, "expected_files", lambda *args: files)
    monkeypatch.setattr(backup, "copy_project", lambda root: None)
    monkeypatch.setattr(backup, "fingerprint", lambda: {"test": True})

    def create(record, z):
        z.writestr("runs/demo.txt", b"archived")
        z.writestr(
            "manifest.json",
            json.dumps(
                {
                    "format": 1,
                    "registration": DIGEST,
                    "environment": {"test": True},
                    "files": files,
                }
            ),
        )

    monkeypatch.setattr(backup, "verified", create)
    path = tmp_path / "example.zip"
    return path, backup.backup(path)


def test_restore_no_overwrite_or_partial_publish(tmp_path, monkeypatch):
    path, h = fixture_archive(tmp_path, monkeypatch)
    dest = tmp_path / "new"
    assert backup.restore(path, dest, h) == 1
    assert (dest / "runs/demo.txt").read_bytes() == b"archived"
    with pytest.raises(FileExistsError):
        backup.restore(path, dest, h)
    with pytest.raises(FileExistsError):
        backup.backup(path)
    with path.open("ab") as stream:
        stream.write(b"damage")
    with pytest.raises(ValueError, match="digest"):
        backup.restore(path, tmp_path / "another", h)
    assert not (tmp_path / "another").exists()


def test_reject_substitution_and_unsafe_archive_members(tmp_path):
    with pytest.raises(ValueError, match="inventory"):
        backup.expected_files({}, {"../x": "bad"})
    for name in ("runs/demo.txt", "../escape", "extras"):
        with ZipFile(io.BytesIO(), "w") as z:
            z.writestr("manifest.json", b"{}")
            z.writestr(name, b"wrong")
            with pytest.raises(ValueError):
                backup.checked_extract(
                    z, tmp_path, {"runs/demo.txt": sha256(b"right").hexdigest()}
                )
    assert not list(tmp_path.iterdir())


def test_failed_extraction_keeps_destination_absent(tmp_path, monkeypatch):
    path, h = fixture_archive(tmp_path, monkeypatch)

    def fail(archive, root, expected):
        (root / "partial").write_bytes(b"first")
        raise OSError("disk full")

    monkeypatch.setattr(backup, "checked_extract", fail)
    with pytest.raises(OSError, match="disk full"):
        backup.restore(path, tmp_path / "restored", h)
    assert list(tmp_path.iterdir()) == [path]


def test_operator_identity_bound_to_checkout(tmp_path, monkeypatch):
    store = tmp_path / "external"
    store.mkdir(mode=0o700)
    repo = tmp_path / "checkout"
    monkeypatch.setattr(ledger, "REPO_ROOT", repo)
    data = json.dumps({"registration": DIGEST, "workspace": str(repo)}).encode()
    (store / "identity.json").write_bytes(data)
    access = {"custody_root": str(store), "custody_sha256": sha256(data).hexdigest()}
    assert ledger.custody(access) == store
    with pytest.raises(ValueError, match="identity"):
        ledger.custody(access | {"custody_sha256": "wrong"})
    monkeypatch.setattr(ledger, "REPO_ROOT", tmp_path / "copy")
    with pytest.raises(ValueError, match="workspace"):
        ledger.custody(access)
    monkeypatch.setattr(ledger, "REPO_ROOT", tmp_path)
    with pytest.raises(ValueError, match="External"):
        ledger.custody(access)


def test_only_one_checkout_can_reserve(tmp_path):
    barrier = Barrier(2)
    authority = tmp_path / "ledger"
    authority.mkdir()

    def attempt(i):
        root = tmp_path / str(i)
        root.mkdir()
        barrier.wait(timeout=10)
        try:
            stage4.reserve_and_publish(
                root,
                {"id": i},
                lambda s: (s / "pair").write_bytes(b"both"),
                ledger=authority,
            )
        except FileExistsError:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, [1, 2])) == 1
    assert ledger.status(authority) == "published"
    assert len(list(tmp_path.glob("*/results/pair"))) == 1


def test_hard_crash_never_reopens_look(tmp_path):
    base = tmp_path / "ledger"
    root = tmp_path / "first"
    for d in (base, root):
        d.mkdir()
    # os._exit bypasses finally handlers, simulating a killed worker.
    script = """import os,sys
from pathlib import Path
from quant.stage4 import reserve_and_publish
from quant.registration import DIGEST
reserve_and_publish(Path(sys.argv[1]),{"id":"synthetic","registration":DIGEST},lambda path:os._exit(17),ledger=Path(sys.argv[2]))
"""
    process = subprocess.run(
        [sys.executable, "-c", script, str(root), str(base)], check=False, timeout=40
    )
    assert process.returncode == 17 and not (root / "results").exists()
    assert ledger.status(base) == "reserved_or_interrupted"
    with pytest.raises(ValueError):
        ledger.record_interruption(base, "wrong id")
    ledger.record_interruption(base, "synthetic")
    assert ledger.status(base) == "invalid"
    with pytest.raises(FileExistsError):
        stage4.reserve_and_publish(
            tmp_path, {"id": "retry"}, lambda s: pytest.fail("ran"), ledger=base
        )


def test_partial_pair_never_publishes(tmp_path):
    with pytest.raises(ValueError, match="Incomplete joint"):
        stage4.reserve_and_publish(
            tmp_path,
            {"id": "demo", "roles": {"primary": "p", "comparison_only": "c"}},
            lambda stage: (stage / "summary.json").write_text("{}"),
        )
    assert (tmp_path / ".private/summary.json").exists()
    assert ledger.status(tmp_path) == "invalid"
    assert not (tmp_path / "results").exists()


def test_write_failure_after_reservation_is_terminal(tmp_path, monkeypatch):
    original = stage4.write_once

    def fail(path, data):
        if path.name != "reserved.json":
            raise OSError("disk full")
        original(path, data)

    monkeypatch.setattr(stage4, "write_once", fail)
    with pytest.raises(OSError, match="disk full"):
        stage4.reserve_and_publish(tmp_path, {"id": "a"}, lambda stage: None)
    assert ledger.status(tmp_path) == "reserved_or_interrupted"
    with pytest.raises(FileExistsError):
        stage4.reserve_and_publish(
            tmp_path, {"id": "b"}, lambda stage: pytest.fail("retry")
        )


def test_external_record_mandatory(tmp_path):
    with pytest.raises(ValueError, match="External"):
        stage4.reserve_and_publish(
            tmp_path,
            {"id": "test", "real_look_consumed": True},
            lambda _: pytest.fail("evaluation"),
        )
    assert not list(tmp_path.iterdir())


def test_worker_boundary_is_read_only_and_offline(tmp_path):
    import os

    from quant.ops.isolated import boundary

    root = tmp_path / "workspace"
    data = root / "data/sample"
    output = root / "runs/private"
    check = boundary(root, ["data/sample"], output)
    check("open", (data, "r", os.O_RDONLY))
    check("open", (output / "book", "w", os.O_WRONLY))
    for path, mode in [
        (data, os.O_WRONLY),
        (root / "data/unlisted", os.O_RDONLY),
        (tmp_path / "other", os.O_RDONLY),
    ]:
        with pytest.raises(PermissionError):
            check("open", (path, None, mode))
    for event in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen"):
        with pytest.raises(PermissionError):
            check(event, ())


def test_rename_failure_preserves_staging_and_external_failure(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "run"
    authority = tmp_path / "ledger"
    root.mkdir()
    authority.mkdir()

    def fail(*args):
        raise OSError("rename failure")

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="rename failure"):
        stage4.reserve_and_publish(
            root,
            {"id": "bad"},
            lambda stage: (stage / "file").write_bytes(b"complete"),
            ledger=authority,
        )
    assert (root / ".private/completed.json").exists() and not (
        root / "results"
    ).exists()
    assert ledger.status(authority) == "invalid"


def test_receipt_failure_cannot_turn_published_results_into_retry(
    tmp_path, monkeypatch
):
    base = tmp_path / "external"
    base.mkdir()
    original = stage4.write_once

    def fail(path, data):
        if path.name == "published.json":
            raise OSError("receipt write failed")
        original(path, data)

    monkeypatch.setattr(stage4, "write_once", fail)
    with pytest.raises(OSError, match="receipt"):
        stage4.reserve_and_publish(
            tmp_path,
            {"id": "demo", "registration": DIGEST},
            lambda p: (p / "done").write_bytes(b"pair"),
            ledger=base,
        )
    assert (tmp_path / "results/completed.json").exists()
    assert ledger.status(base) == "reserved_or_interrupted"
    with pytest.raises(FileExistsError):
        stage4.reserve_and_publish(
            tmp_path, {"id": "retry"}, lambda p: pytest.fail("reused"), ledger=base
        )
