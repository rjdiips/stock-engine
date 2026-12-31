"""Run the sealed CI suite from a disposable copy with no market or run files."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from quant.ops.workspace import copy_project

# Exclude checked-in market fixtures, benchmark and current-universe tests.
EXCLUDED = [
    "tests/test_metrics.py::test_official_year",
    "tests/test_config.py::test_repo_",
    "tests/test_sources.py::test_parse_bhavcopy_fixture",
    "tests/test_sources.py::test_parse_bhavcopy_skips_repeated_headers_and_blank_rows",
    "tests/test_sources.py::test_fetch_bhavcopy_http_behaviour",
    "tests/test_sources.py::test_wrong_session_bhavcopy_is_never_cached",
]


def main():
    with TemporaryDirectory() as temp:
        # Windows runners can supply an 8.3 alias for the user temp directory.
        root = Path(temp).resolve(strict=True)
        copy_project(root, tests=True)
        env = os.environ | {
            "TEMP": str(root.parent),
            "TMP": str(root.parent),
            "TMPDIR": str(root.parent),
            "PYTHONPATH": str(root / "src"),
            "PYTHONNOUSERSITE": "1",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONUTF8": "1",
        }
        for args in [
            [
                "-c",
                (
                    "from pathlib import Path\n"
                    "from quant.config import REPO_ROOT\n"
                    "cwd = Path.cwd().resolve(strict=True)\n"
                    "if REPO_ROOT != cwd:\n"
                    "    raise SystemExit(f'Imported {REPO_ROOT}, expected isolated copy at {cwd}')"
                ),
            ],
            ["-m", "quant.cli", "readiness"],
            [
                "-m",
                "pytest",
                "--tb=short",
                *["--deselect=" + name for name in EXCLUDED],
            ],
        ]:
            subprocess.run([sys.executable, *args], cwd=root, env=env, check=True)


if __name__ == "__main__":
    main()
