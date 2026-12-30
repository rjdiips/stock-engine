"""Prepare and verify a Stage 4 vintage without running either strategy."""

import argparse
import json
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from quant.config import REPO_ROOT
from quant.registration import DIGEST, verify
from quant.walkforward import CONFIG

from .audit import REHEARSAL, digest
from .ledger import custody, now, write_once
from .trust import ACCESS_DIGEST
from .vintage import inspect_vintage, save

BASE = REPO_ROOT / "runs/stage4-vintages"


def scope(record, dry):
    return {
        "registration": DIGEST,
        "roles": record["roles"],
        "dry_run": dry,
        "window": asdict(REHEARSAL) if dry else record["window"],
    }


def validate_scope(document, record, dry):
    if (
        document.get("dry_run") is not dry
        or any(document.get(k) != v for k, v in scope(record, dry).items())
        or document.get("authorized") is not (not dry)
    ):
        raise ValueError("Wrong release scope")


def admission(dry):
    record = verify(development=True)
    if record["authorized"] or record["looks_used"] or record["status"] != "sealed":
        raise ValueError("Unexpected registration state")
    if dry is True:
        return record, {"authorization": "SIMULATION ONLY", "authorized_on": None}
    end = date.fromisoformat(record["window"]["end"])
    today = date.fromisoformat(now()[:10])
    if dry is not False or not ACCESS_DIGEST or today <= end:
        raise ValueError("Registered vintage access is sealed")
    path = CONFIG / "stage4-access.json"
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != ACCESS_DIGEST:
        raise ValueError("Untrusted access authorization")
    access = json.loads(raw)
    validate_scope(access, record, False)
    if (
        not access["authorization"].strip()
        or not end < date.fromisoformat(access["authorized_on"]) <= today
        or not re.fullmatch("[0-9a-f]{64}", access.get("sessions_sha256", ""))
        or access["complete_window_available"] is not True
    ):
        raise ValueError("Missing authorization or incomplete window")
    custody(access)
    return record, access | {"access_sha256": ACCESS_DIGEST}


def evidence(record, dry, archive=None):
    code = Path(__file__).parent.parent
    hashes = {
        p.relative_to(code).as_posix(): digest(p)
        for p in sorted(code.rglob("*.py"))
        if p != code / "stage4/trust.py"
    }
    facts, inventory = inspect_vintage(record, dry, archive=archive)
    if archive is not None:
        for name, value in hashes.items():
            save(archive, "quant/" + name, (code / name).read_bytes(), value)
    return facts, inventory | {"code": hashes}


def read(path):
    return json.loads(path.read_bytes())


@dataclass(frozen=True)
class Case:
    key: str
    dry: bool

    def __post_init__(self):
        if not re.fullmatch("[0-9a-f]{32}", self.key) or type(self.dry) is not bool:
            raise ValueError("Invalid vintage identifier or mode")

    @property
    def root(self):
        return BASE / ("dry" if self.dry else "registered") / self.key

    def identity(self, record, access):
        return scope(record, self.dry) | {
            "data_vintage": self.key,
            "access": access,
            "archive_sha256": digest(self.root / "inputs.zip"),
            "destination": "runs/stage4-dry/<run-id>"
            if self.dry
            else f"runs/stage4/{record['id']}",
        }

    def validate(self):
        record, access = admission(self.dry)
        vintage = read(self.root / "vintage.json")
        inventory = self.root / "inventory.json"
        facts, current = evidence(record, self.dry)
        expected = self.identity(record, access) | {
            "evidence": facts,
            "inventory_sha256": digest(inventory),
        }
        if vintage != expected or read(inventory) != current:
            raise ValueError("Vintage or inventory changed")
        return vintage

    def decision(self, stage, actor, note, expected, accepted):
        target = "vintage.json" if stage == "review" else "review.json"
        actual = digest(self.root / target)
        if self.dry:
            actor = f"SIMULATED {stage}"
            note = note or "Development workflow exercise only"
            if expected is None:
                expected = actual
        if not actor.strip() or not note.strip() or expected != actual:
            raise ValueError("Actor, review notes and exact prior digest required")
        return {
            "stage": stage,
            "actor": actor,
            "note": note,
            "accepted": accepted,
            "simulated": self.dry,
            "prior_sha256": actual,
            "utc": now(),
        }

    def review(self, *, actor="", note="", expected=None, accepted=True):
        self.validate()
        write_once(
            self.root / "review.json",
            self.decision("review", actor, note, expected, accepted),
        )

    def validate_decision(self, value, stage):
        expected = self.decision(
            stage,
            value.get("actor", ""),
            value.get("note", ""),
            value.get("prior_sha256"),
            True,
        )
        if (
            value.get("accepted") is not True
            or not value.get("utc")
            or value != expected | {"utc": value["utc"]}
        ):
            raise ValueError(f"Missing or rejected {stage}")

    def release(self, decision):
        vintage = self.validate()
        review = read(self.root / "review.json")
        self.validate_decision(review, "review")
        self.validate_decision(decision, "approval")
        start = vintage["access"]["authorized_on"]
        if not datetime.fromisoformat(review["utc"]) <= datetime.fromisoformat(
            decision["utc"]
        ) <= datetime.fromisoformat(now()) or (start and review["utc"][:10] < start):
            raise ValueError("Invalid decision chronology")
        if decision["actor"].strip().casefold() == review["actor"].strip().casefold():
            raise ValueError("Approval needs an independent reviewer")
        facts = vintage["evidence"]
        return {
            k: facts[k]
            for k in ("pit_sha256", "calendar_sha256", "tri_sha256", "rights_archives")
        } | {
            **{k: v for k, v in vintage.items() if k != "evidence"},
            "authorization": vintage["access"]["authorization"],
            "authorized_on": vintage["access"]["authorized_on"],
            "authorized": not self.dry,
            "vintage_sha256": digest(self.root / "vintage.json"),
            "calendar_and_events_reviewed": True,
            "approval": decision,
        }

    def approve(self, *, actor="", note="", expected=None):
        decision = self.decision("approval", actor, note, expected, True)
        write_once(self.root / "release.json", self.release(decision))

    def check(self):
        release = read(self.root / "release.json")
        validate_scope(release, verify(), self.dry)
        if release != self.release(release["approval"]):
            raise ValueError("Release changed")
        return release


def prepare(dry):
    record, access = admission(dry)
    case = Case(uuid4().hex, dry)
    case.root.mkdir(parents=True, exist_ok=False)
    with ZipFile(case.root / "inputs.zip", "x") as archive:
        facts, inventory = evidence(record, dry, archive)
    write_once(case.root / "inventory.json", inventory)
    write_once(
        case.root / "vintage.json",
        case.identity(record, access)
        | {"inventory_sha256": digest(case.root / "inventory.json"), "evidence": facts},
    )
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "step", choices=("prepare", "review", "reject", "approve", "check", "rehearse")
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--registered", action="store_true")
    parser.add_argument("--id")
    parser.add_argument("--actor", default="")
    parser.add_argument("--note", default="")
    parser.add_argument("--expected")
    args = parser.parse_args()
    step = args.step
    if step == "rehearse" and not args.dry_run:
        parser.error("Automatic rehearsal is development only")
    if (step in ("prepare", "rehearse")) != (args.id is None):
        parser.error("Supply --id only for existing vintages")
    try:
        case = prepare(args.dry_run) if args.id is None else Case(args.id, args.dry_run)
        options = {"actor": args.actor, "note": args.note, "expected": args.expected}
        if step in ("review", "reject", "rehearse"):
            case.review(accepted=step != "reject", **options)
        if step in ("approve", "rehearse"):
            case.approve(**options)
        if step in ("check", "rehearse"):
            case.check()
        name = {"prepare": "vintage", "review": "review", "reject": "review"}.get(
            step, "release"
        )
        path = case.root / f"{name}.json"
        print(
            "SIMULATION ONLY. Holdout sealed."
            if case.dry
            else "Separate release pin required."
        )
        print(path)
        print(digest(path))
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Vintage stopped: {exc}\n")


if __name__ == "__main__":
    main()
