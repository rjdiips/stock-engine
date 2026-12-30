"""Reproducible development runtime. No market loader on the default path."""

import json
import platform
import re
import sys
import tomllib
from hashlib import sha256
from importlib.metadata import distributions

from quant.config import REPO_ROOT
from quant.registration import DIGEST, text_digest, verify
from quant.stage4 import trust


def normalized(name):
    return re.sub("[-_.]+", "-", name).lower()


def check_packages(expected, actual):
    if actual != expected:
        drift = sorted(
            k
            for k in expected.keys() | actual.keys()
            if expected.get(k) != actual.get(k)
        )
        raise ValueError(f"Environment drift: {drift}. Run uv sync --locked.")


def fingerprint():
    python = (REPO_ROOT / ".python-version").read_text().strip()
    if (
        platform.python_implementation() != "CPython"
        or platform.python_version() != python
    ):
        raise ValueError(f"Expected CPython {python}")
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf8"))
    # These are the only conditional packages in the v1 lock.
    excluded = set() if sys.platform == "win32" else {"tzdata", "colorama"}
    expected = {
        p["name"]: p["version"] for p in lock["package"] if p["name"] not in excluded
    }
    actual = {normalized(d.name): d.version for d in distributions()}
    check_packages(expected, actual)
    env = {
        "python": python,
        "platform": sys.platform,
        "machine": platform.machine(),
        "packages": dict(sorted(actual.items())),
        "lock": text_digest(REPO_ROOT / "uv.lock"),
        "project": text_digest(REPO_ROOT / "pyproject.toml"),
    }
    return env | {
        "sha256": sha256(json.dumps(env, sort_keys=True).encode()).hexdigest()
    }


def sealed():
    record = verify()
    if (
        record["status"] != "sealed"
        or record["authorized"]
        or record["looks_used"]
        or trust.ACCESS_DIGEST is not None
        or trust.RELEASE_DIGEST is not None
    ):
        raise ValueError("Expected sealed registration and unset operator pins")
    return record


def readiness(*, development=False):
    record = sealed()
    result = {
        "environment": fingerprint(),
        "registration": DIGEST,
        "locked_files": len(record["frozen_text_sha256"]),
        "authorization": "sealed",
        "registered_looks_used": record["looks_used"],
        "development": "not requested",
    }
    if development:
        from quant.stage4 import verify_prefix

        from .backup import verify_inputs

        prepared = verify_inputs(record)
        verify_prefix(prepared, record)
        result["development"] = {
            "sessions": len(prepared[2]),
            "books_verified": 6,
            "evidence_files": len(record["development_sha256"]),
        }
    return result
