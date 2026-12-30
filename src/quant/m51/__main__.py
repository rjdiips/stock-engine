import argparse
from pathlib import Path

from .validation import validate

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Reproduce the development folds and robustness grid"
    )
    parser.add_argument("--output", required=True, type=Path)
    validate(parser.parse_args().output)
