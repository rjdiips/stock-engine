"""External single-family custody for a future independently provisioned runner."""

import json
import os
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from quant.config import REPO_ROOT
from quant.registration import DIGEST


def now():
    return datetime.now(UTC).isoformat()


def write_once(path, content):
    with path.open("x", encoding="utf8") as f:
        json.dump(content, f, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    if os.name == "posix":
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def custody(access):
    """Only the pinned access record can select a pre-existing private directory."""
    base = Path(access.get("custody_root", ""))
    if (
        not base.is_absolute()
        or not base.is_dir()
        or base.resolve() != base
        or base.is_relative_to(REPO_ROOT)
        or REPO_ROOT.is_relative_to(base)
    ):
        raise ValueError("External Stage 4 custody required")
    if os.name == "posix" and base.stat().st_mode & 0o077:
        raise ValueError("Custody must be private")
    identity = base / "identity.json"
    if identity.resolve() != identity:
        raise ValueError("Redirected custody identity")
    raw = identity.read_bytes()
    if sha256(raw).hexdigest() != access.get("custody_sha256"):
        raise ValueError("Untrusted custody identity")
    owner = json.loads(raw)
    if owner["registration"] != DIGEST or owner["workspace"] != str(REPO_ROOT):
        raise ValueError("Unapproved execution workspace")
    for name in ("reserved", "invalid", "published"):
        if os.path.lexists(base / f"{name}.json"):
            raise FileExistsError("Family already reserved or pending review")
    return base


def status(base):
    """A reservation alone is terminal for retry eligibility, including torn writes."""
    if (base / "invalid.json").exists():
        return "invalid"
    if (base / "published.json").exists():
        return "published"
    if os.path.lexists(base / "reserved.json"):
        return "reserved_or_interrupted"
    return "unused"


def record_interruption(base, run_id):
    """Operator recovery only, after confirming the process has stopped."""
    if status(base) != "reserved_or_interrupted":
        raise ValueError("No pending reservation")
    reservation = json.loads((base / "reserved.json").read_bytes())
    if reservation["id"] != run_id or reservation["registration"] != DIGEST:
        raise ValueError("Wrong reservation")
    write_once(
        base / "invalid.json",
        {"id": run_id, "failed_utc": now(), "error": "interrupted"},
    )
