import json
from datetime import date

import pytest

from quant.registration import verify
from quant.stage4 import release
from quant.stage4.audit import authorized_release


@pytest.fixture(autouse=True)
def synthetic_registration(monkeypatch):
    # Test fixture uses synthetic vintages without archived private runs.
    monkeypatch.setattr(release, "verify", lambda **kwargs: verify())
    monkeypatch.setattr("quant.stage4.verify", lambda **kwargs: verify())


def test_registered_preparation_is_sealed_before_data(monkeypatch):
    monkeypatch.setattr(
        release, "inspect_vintage", lambda *a, **k: pytest.fail("read data")
    )
    with pytest.raises(ValueError, match="sealed"):
        release.prepare(False)
    with pytest.raises(ValueError, match="sealed"):
        authorized_release(verify(), date.max)


def test_dry_chain_and_drift(tmp_path, monkeypatch):
    case = fake_case(tmp_path, monkeypatch)
    with pytest.raises(FileNotFoundError):
        case.approve()
    case.review()
    case.approve()
    approved = case.check()
    assert approved["dry_run"] and not approved["authorized"]
    with pytest.raises(FileExistsError):
        case.approve()
    with pytest.raises(ValueError):
        release.validate_scope(approved, verify(), False)
    (case.root / "review.json").write_text("{}")
    with pytest.raises(ValueError):
        case.check()


def fake_case(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "BASE", tmp_path)
    monkeypatch.setattr(
        release,
        "inspect_vintage",
        lambda *a, **k: (
            {
                "pit_sha256": "initial",
                "tri_sha256": "tri",
                "calendar_sha256": "cal",
                "rights_archives": {},
            },
            {"sources": {}},
        ),
    )
    return release.prepare(True)


def test_rejection_is_terminal(tmp_path, monkeypatch):
    case = fake_case(tmp_path, monkeypatch)
    case.review(accepted=False, note="unresolved action")
    with pytest.raises(ValueError):
        case.approve()
    with pytest.raises(FileExistsError):
        case.review()
    assert not (case.root / "release.json").exists()


def test_changed_inventory_blocks_before_approval(tmp_path, monkeypatch):
    case = fake_case(tmp_path, monkeypatch)
    case.review()
    (case.root / "inventory.json").write_text(
        json.dumps({"sources": {"extra": "changed"}})
    )
    with pytest.raises(ValueError):
        case.approve()


def test_changed_vintage_blocks_runner(tmp_path, monkeypatch):
    case = fake_case(tmp_path, monkeypatch)
    case.review()
    case.approve()
    monkeypatch.setattr(
        release, "inspect_vintage", lambda *a, **k: ({"pit_sha256": "changed"}, {})
    )
    with pytest.raises(ValueError):
        case.check()


@pytest.mark.parametrize("key", ["../bad", "", "a" * 31, "A" * 32])
def test_fixed_bundle_paths(key):
    with pytest.raises(ValueError):
        release.Case(key, True)


def test_changed_archive_blocks_review(tmp_path, monkeypatch):
    case = fake_case(tmp_path, monkeypatch)
    with (case.root / "inputs.zip").open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="changed"):
        case.review()


def test_bad_prior_digest_does_not_write_decision(tmp_path, monkeypatch):
    case = fake_case(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="digest"):
        case.review(expected="wrong")
    assert not (case.root / "review.json").exists()
    case.review()
    with pytest.raises(ValueError, match="digest"):
        case.approve(expected="wrong")
    assert not (case.root / "release.json").exists()


def test_mixed_modes_and_modified_release_block_runner(tmp_path, monkeypatch):
    from quant.stage4 import run

    case = fake_case(tmp_path, monkeypatch)
    case.review()
    case.approve()
    monkeypatch.setattr(
        "quant.stage4.preflight", lambda *a: pytest.fail("started runner")
    )
    with pytest.raises(ValueError, match="fixed"):
        run(release_id=case.key)
    path = case.root / "release.json"
    approved = json.loads(path.read_text())
    for change in (
        {"authorized": True},
        {"roles": {}},
        {"tri_sha256": "other"},
        {"window": {}},
        {"dry_run": False},
    ):
        path.write_text(json.dumps(approved | change))
        with pytest.raises(ValueError):
            run(dry_run=True, release_id=case.key)


def test_standalone_tri_requires_exact_coverage(tmp_path):
    import pandas as pd

    from quant.stage4.audit import tri_prefix

    path = tmp_path / "levels.csv"
    prefix = b"date,index\n2015-01-01,1\n"
    path.write_bytes(prefix + b"extra")
    days = pd.date_range("2015-01-01", periods=1)
    assert tri_prefix(path, days) == prefix
    with pytest.raises(ValueError, match="extra"):
        tri_prefix(path, days, standalone=True)


def test_registered_review_requires_independent_approval(tmp_path, monkeypatch):
    from quant.stage4.audit import digest

    fake_case(tmp_path, monkeypatch)
    # Simulate the external gate in memory. All inputs and decisions are synthetic.
    monkeypatch.setattr(
        release,
        "admission",
        lambda dry: (
            verify(),
            {"authorized_on": "2015-01-01", "authorization": "test"},
        ),
    )
    case = release.prepare(False)
    with pytest.raises(ValueError):
        case.review()
    case.review(
        actor="Reviewer", note="reviewed", expected=digest(case.root / "vintage.json")
    )
    prior = digest(case.root / "review.json")
    with pytest.raises(ValueError, match="independent"):
        case.approve(actor=" reviewer ", note="approved", expected=prior)
    assert not (case.root / "release.json").exists()
