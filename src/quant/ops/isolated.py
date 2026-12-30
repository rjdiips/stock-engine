"""Run only in a clean development restore with its own isolated interpreter."""

import json
import os
import sys
import tempfile
from pathlib import Path

from quant.config import REPO_ROOT


def boundary(root, inputs, output):
    """Python I/O guard for the worker process, never installed by importing quant."""
    runtime = Path(sys.base_prefix).resolve()
    protected = {root / name for name in inputs}
    source = [root / p for p in ("src", "configs", "docs", ".venv")]
    source.append(runtime)

    def check(event, args):
        if event in {
            "socket.connect",
            "socket.getaddrinfo",
            "subprocess.Popen",
            "os.system",
        }:
            raise PermissionError("Offline development worker")
        if event != "open" or isinstance(args[0], int):
            return
        name, _, flags = args
        path = Path(os.fsdecode(name)).resolve()
        if path.is_relative_to(output):
            return
        if flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_TRUNC):
            raise PermissionError(f"Read-only input: {path}")
        if path in protected or any(path.is_relative_to(p) for p in source):
            return
        if path.parent == root and path.name in {
            ".python-version",
            "pyproject.toml",
            "uv.lock",
        }:
            return
        raise PermissionError(f"Outside development inventory: {path}")

    return check


def main():
    from quant.ops.backup import RAW, TRI, expected_files
    from quant.ops.environment import fingerprint, sealed
    from quant.registration import DIGEST
    from quant.stage4 import run
    from quant.stage4.audit import digest, tri_prefix

    root = REPO_ROOT
    if not sys.flags.isolated or Path(sys.prefix).resolve() != root / ".venv":
        raise ValueError("Use the restored .venv Python with -I")
    receipt = root / ".development-restore.json"
    if not receipt.is_file() or receipt.resolve() != receipt:
        raise ValueError("Requires a fresh development restore")
    meta = json.loads(receipt.read_bytes())
    record = sealed()
    if meta["registration"] != DIGEST or meta["environment"] != fingerprint():
        raise ValueError("Restore environment changed")
    files = meta["files"]
    sources = {k.removeprefix(RAW): v for k, v in files.items() if k.startswith(RAW)}
    if expected_files(record, sources) != files:
        raise ValueError("Restored inventory changed")
    for name, expected in files.items():
        path = root / name
        if path.resolve() != path or path.stat().st_nlink != 1:
            raise ValueError("Redirected or shared input")
        # Reject appended data without reading even one extra observation.
        if name == TRI and path.stat().st_size != len(tri_prefix(path, range(1734))):
            raise ValueError("Unexpected TRI size")
        if digest(path) != expected:
            raise ValueError(f"Modified development input: {name}")
    runs = root / "runs"
    output = runs / "stage4-dry"
    if output.resolve() != output or output.exists():
        raise ValueError("Require a fresh private output directory")
    output.mkdir(mode=0o700)
    tempfile.tempdir = str(output)
    sys.dont_write_bytecode = True
    sys.addaudithook(boundary(root, files, output))
    print(run(dry_run=True) / "report.html")


if __name__ == "__main__":
    main()
