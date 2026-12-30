"""Portable development inputs only. Never enumerate data/ or runs/."""

import argparse
import json
import os
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from quant.config import REPO_ROOT
from quant.m51.validation import check_bytes
from quant.registration import DIGEST, verify
from quant.stage4.audit import REHEARSAL, preflight, tri_prefix
from quant.walkforward import validate_protocol

from .environment import fingerprint, sealed
from .workspace import copy_project

# Exact development inputs from the independently reconciled M5.1 vintage
# 957329c38498432b8f335fa28eee9cf9. The shared TRI is never copied as a file.
PIT = "data/pit_2015_2021/"
RAW = "data/raw/equities/"
TRI = PIT + "raw/nifty50_tri.csv"
SOURCE_SET = "32f4c65db18cbf977f4309c2eb188e81838d49962d001dcdd6ff65ab6a6dcfc7"
SNAPSHOT = {
    PIT
    + "pit.json": "a998f3b1e663227ff6532695b5bf19058d00b98326d8fcf185c12af0ac1b5427",
    PIT
    + "membership.parquet": "921329a77184b02a7170d400d25f1f5b881a9b884c7f635d42c6ac0480ac3db9",
    PIT
    + "exceptions.csv": "961fa6b3c559e9587bbc27ac8b12e823ebe4925cf5a7cc945ca9e0245937e12f",
    PIT
    + "processed/calendar.parquet": "f2adfcb13c6f917d0d562ca357d3b42d9d2bdb6d5486252b67e41204ad0e50eb",
    PIT
    + "processed/bars.parquet": "49cfc24d74138209d0add33d224a1e7c697e1ea1544d329cd837b5a5078aae8d",
    PIT
    + "processed/corporate_actions.parquet": "89edc15558717544567b0a35684e94fa5c565de0fce053332b7f0951fc067652",
    TRI: "f425856fb0d71e594e3664b45342a749a055737c2b174c0b8a2e839e8ecb8c34",
}


def expected_files(record, sources):
    # Check the pinned map BEFORE using any of its keys as path components.
    if sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest() != SOURCE_SET:
        raise ValueError("Unexpected development source inventory")
    runs = {
        k: v for k, v in validate_protocol()["inputs"].items() if k.startswith("runs/")
    }
    return (
        SNAPSHOT
        | runs
        | record["development_sha256"]
        | {RAW + k: v for k, v in sources.items()}
    )


def local(name):
    path = REPO_ROOT / name
    if path.resolve() != path:
        raise ValueError(f"Redirected input: {name}")
    return path


def verified(record, archive=None):
    verify(development=True)
    for name, h in validate_protocol()["inputs"].items():
        check_bytes(local(name), h)
    prepared = preflight(record, REHEARSAL)
    dates = prepared[2].index
    names = [f"{d:%Y%m%d}.zip" for d in dates] + [
        f"actions-{y}.json" for y in range(2015, 2022)
    ]
    sources = {}
    for name in names:
        raw = local(RAW + name).read_bytes()
        sources[name] = sha256(raw).hexdigest()
        if archive is not None:
            archive.writestr(RAW + name, raw)
    files = expected_files(record, sources)
    for name, expected in files.items():
        if name.startswith(RAW):
            continue
        raw = (
            tri_prefix(local(name), dates) if name == TRI else local(name).read_bytes()
        )
        if sha256(raw).hexdigest() != expected:
            raise ValueError(f"Development drift: {name}")
        if archive is not None:
            archive.writestr(name, raw)
    if archive is not None:
        manifest = {
            "format": 1,
            "registration": DIGEST,
            "environment": fingerprint(),
            "files": files,
        }
        archive.writestr(
            "manifest.json", json.dumps(manifest, sort_keys=True, indent=2)
        )
    return prepared


def verify_inputs(record):
    return verified(record)


def checked_extract(archive, root, expected):
    entries = archive.infolist()
    if len(entries) != len(expected) + 1 or set(archive.namelist()) != set(expected) | {
        "manifest.json"
    }:
        raise ValueError("Missing, extra or repeated archive member")
    for name, h in expected.items():
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Unsafe archive member")
        raw = archive.read(name)
        if sha256(raw).hexdigest() != h:
            raise ValueError(f"Corrupt archive member: {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(raw)


def backup(target):
    record = sealed()
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp) / "development.zip"
        with ZipFile(path, "x") as archive:
            verified(record, archive)
        with path.open("rb") as f:
            digest = file_digest(f, "sha256").hexdigest()
        # Atomic publication with no replacement, including concurrent backups.
        if os.name == "nt":
            path.rename(target)  # Windows rename fails if the target exists.
        else:
            os.link(path, target)
    return digest


def restore(source, destination, expected_sha256):
    record = sealed()
    if destination.exists():
        raise FileExistsError(destination)
    with source.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise ValueError("Backup digest mismatch")
        stream.seek(0)
        with ZipFile(stream) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["format"] != 1 or manifest["registration"] != DIGEST:
                raise ValueError("Wrong backup scope")
            if manifest["environment"] != fingerprint():
                raise ValueError("Restore environment differs from backup")
            files = manifest["files"]
            sources = {
                k.removeprefix(RAW): v for k, v in files.items() if k.startswith(RAW)
            }
            expected = expected_files(record, sources)
            if files != expected:
                raise ValueError("Invalid file inventory")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=destination.parent) as temp:
                root = Path(temp) / "workspace"
                root.mkdir(mode=0o700)
                # Code always comes from the trusted local checkout, never the ZIP.
                copy_project(root)
                checked_extract(archive, root, expected)
                (root / ".development-restore.json").write_text(
                    json.dumps(
                        manifest | {"archive_sha256": expected_sha256}, indent=2
                    ),
                    encoding="utf8",
                )
                root.rename(destination)
    return len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="step", required=True)
    sub.add_parser("create").add_argument("archive", type=Path)
    recover = sub.add_parser("restore")
    recover.add_argument("archive", type=Path)
    recover.add_argument("destination", type=Path)
    recover.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        if args.step == "create":
            print(backup(args.archive), args.archive)
        else:
            print(
                restore(args.archive, args.destination, args.sha256),
                "verified development files restored",
            )
    except (BadZipFile, KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"Stopped: {exc}\n")


if __name__ == "__main__":
    main()
