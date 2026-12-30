"""Only copy reviewed code, settings and documentation into isolated workspaces."""

from pathlib import Path
from shutil import copyfile

from quant.config import REPO_ROOT
from quant.registration import RECORD, verify


def project_files(*, tests=False):
    paths = set(verify()["frozen_text_sha256"])
    paths.update(
        (
            "pyproject.toml",
            "uv.lock",
            ".python-version",
            "README.md",
            ".gitignore",
            RECORD.relative_to(REPO_ROOT).as_posix(),
            "configs/tax.toml",
        )
    )
    for folder in ["src/quant", "tests"] if tests else ["src/quant"]:
        paths.update(
            p.relative_to(REPO_ROOT).as_posix()
            for p in (REPO_ROOT / folder).rglob("*.py")
        )
    paths.update(
        p.relative_to(REPO_ROOT).as_posix()
        for p in (REPO_ROOT / "configs/experiments").glob("exp-*.toml")
    )
    return sorted(paths)


def copy_project(destination: Path, *, tests=False):
    for name in project_files(tests=tests):
        source = REPO_ROOT / name
        if source.resolve() != source:
            raise ValueError(f"Unexpected redirected path: {name}")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
