import argparse

from . import run


def main():
    parser = argparse.ArgumentParser(
        description="Sealed Stage 4 runner. Development rehearsal only."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--registered",
        action="store_true",
        help="Requires a separate approved release. Currently sealed.",
    )
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Use the locked 2015–2021 development snapshot.",
    )
    parser.add_argument(
        "--release-id", help="Verify this simulated release before a dry run"
    )
    args = parser.parse_args()
    try:
        result = run(dry_run=args.dry_run, release_id=args.release_id)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Stage 4 stopped: {exc}\n")
    label = (
        "Development rehearsal complete. Holdout sealed."
        if args.dry_run
        else "Joint evaluation complete."
    )
    print(f"{label} {result / 'report.html'}")


if __name__ == "__main__":
    main()
