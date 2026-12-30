"""quant — NSE strategy research and backtesting framework."""

import sys

__version__ = "0.1.0"

# This frozen module has its own -m entry point outside the quant CLI.
# Stop that invocation before Python imports the mixed-cache loader.
if sys.argv[0:1] == ["-m"] and "-m" in sys.orig_argv:
    module = sys.orig_argv[sys.orig_argv.index("-m") + 1 :][:1]
    if module == ["quant.robustness"]:
        raise SystemExit(
            "Legacy robustness is sealed. Use python -m quant.m51 --output <new directory>."
        )
