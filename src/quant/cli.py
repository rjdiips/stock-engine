"""Command-line interface for the quant package.

Commands:

    quant backtest <config>  simulate a daily delivery basket

    quant data sync    download/refresh NSE daily data into data/processed/
    quant data check   run data-quality checks, write reports/data_quality.md
    quant data info    show what is currently stored
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from quant.config import (
    DEFAULT_DATA_DIR,
    DEFAULT_EVENTS_FILE,
    DEFAULT_REPORT_FILE,
    ConfigError,
    load_data_config,
)
from quant.data.portal import DataPortal
from quant.data.quality import load_reviewed_events, run_quality_checks
from quant.data.store import ParquetStore, TableMissingError
from quant.data.sync import SyncSummary, sync_data

EXIT_OK = 0
EXIT_ERROR = 1


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"invalid date '{value}' (expected YYYY-MM-DD)"
        ) from exc


def _add_data_dir(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help=f"data directory (default: {DEFAULT_DATA_DIR})",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quant",
        description="NSE strategy research and backtesting toolkit",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ready = sub.add_parser(
        "readiness", help="Verify the environment and sealed registration"
    )
    ready.add_argument(
        "--development",
        action="store_true",
        help="Also check the bounded development inputs and replay",
    )
    ready.set_defaults(func=cmd_readiness)

    walk = sub.add_parser("walk-forward", help="run the frozen M5 development protocol")
    walk.add_argument("--output", type=Path, required=True)
    walk.set_defaults(func=cmd_walk_forward)

    backtest = sub.add_parser("backtest", help="run a daily basket simulation")
    backtest.add_argument("config", type=Path)
    backtest.add_argument("--output", type=Path, help="new output directory")
    backtest.add_argument(
        "--rights",
        action="store_true",
        help="account for reviewed PIT rights using cached NSE quotes",
    )
    _add_data_dir(backtest)
    backtest.set_defaults(func=cmd_backtest)

    data = sub.add_parser("data", help="download, inspect and validate market data")
    data_sub = data.add_subparsers(dest="data_command", required=True)

    # ---- quant data sync --------------------------------------------------
    p_sync = data_sub.add_parser(
        "sync", help="download NSE daily data into the local store"
    )
    _add_data_dir(p_sync)
    p_sync.add_argument(
        "--start", type=_parse_date, default=None, help="first date (default: config)"
    )
    p_sync.add_argument(
        "--end",
        type=_parse_date,
        default=None,
        help="last date (default: latest completed session)",
    )
    p_sync.add_argument(
        "--bhavcopy-sessions",
        type=int,
        default=None,
        help="number of recent bhavcopy sessions to fetch for cross-checking (default: config)",
    )
    p_sync.add_argument(
        "--no-bhavcopy", action="store_true", help="skip the NSE bhavcopy download"
    )
    p_sync.add_argument(
        "--config", type=Path, default=None, help="path to data config TOML"
    )
    p_sync.set_defaults(func=cmd_sync)

    # ---- quant data check -------------------------------------------------
    p_check = data_sub.add_parser(
        "check", help="run data-quality checks and write a Markdown report"
    )
    _add_data_dir(p_check)
    p_check.add_argument(
        "--report",
        type=Path,
        default=None,
        help=f"report path (default: {DEFAULT_REPORT_FILE})",
    )
    p_check.add_argument(
        "--events",
        type=Path,
        default=None,
        help=f"reviewed-events TOML (default: {DEFAULT_EVENTS_FILE})",
    )
    p_check.set_defaults(func=cmd_check)

    # ---- quant data info --------------------------------------------------
    p_info = data_sub.add_parser("info", help="show what data is currently stored")
    _add_data_dir(p_info)
    p_info.set_defaults(func=cmd_info)

    tri = data_sub.add_parser("tri", help="download NIFTY 50 total-return levels")
    _add_data_dir(tri)
    tri.add_argument("--start", type=_parse_date)
    tri.add_argument("--end", type=_parse_date)
    tri.set_defaults(func=cmd_tri)
    pit = data_sub.add_parser("pit", help="build a date-verified liquidity universe")
    _add_data_dir(pit)
    pit.add_argument("--start", type=_parse_date, required=True)
    pit.add_argument("--end", type=_parse_date, required=True)
    pit.add_argument("--output", type=Path, required=True)
    pit.add_argument("--size", type=int, default=30)
    pit.add_argument("--lookback", type=int, default=60)
    pit.add_argument("--buffer", type=int, default=5)
    pit.set_defaults(func=cmd_pit)
    return parser


def _print_sync_summary(summary: SyncSummary) -> None:
    print()
    print(
        f"Sync complete: {summary.calendar_first} .. {summary.calendar_last} "
        f"({summary.calendar_sessions:,} trading sessions)"
    )
    print(
        f"  stocks   : {summary.n_symbols_fetched}/{summary.n_symbols} symbols, "
        f"{summary.n_bar_rows:,} bars ({summary.first_bar_date} .. {summary.last_bar_date})"
    )
    print(f"  indices  : {', '.join(summary.indices)} ({summary.n_index_rows:,} rows)")
    print(
        f"  actions  : {summary.n_dividends:,} dividends, {summary.n_splits:,} splits"
    )
    print(
        f"  bhavcopy : {len(summary.bhavcopy_fetched)} fetched, "
        f"{len(summary.bhavcopy_skipped)} already stored, "
        f"{len(summary.bhavcopy_missing)} not in archive, "
        f"{len(summary.bhavcopy_failed)} failed"
    )
    if summary.failed_symbols:
        print(f"  warning  : failed symbols: {summary.failed_symbols}")
    if summary.universe_survivorship_bias:
        print(
            f"  note     : universe '{summary.universe_name}' is a {summary.universe_as_of} snapshot "
            "applied backwards (survivorship-biased; M4 replaces it)"
        )
    print("  manifest : data/raw/sync_manifest.json")
    print()
    print("Next: run `quant data check` to validate the data.")


def cmd_sync(args: argparse.Namespace) -> int:
    config = load_data_config(args.config)
    root = args.data_dir or DEFAULT_DATA_DIR
    summary = sync_data(
        root,
        config=config,
        start=args.start,
        end=args.end,
        bhavcopy_sessions=args.bhavcopy_sessions,
        include_bhavcopy=not args.no_bhavcopy,
        log=print,
    )
    _print_sync_summary(summary)
    return EXIT_OK


def cmd_check(args: argparse.Namespace) -> int:
    root = args.data_dir or DEFAULT_DATA_DIR
    store = ParquetStore(root)
    events_path = getattr(args, "events", None) or DEFAULT_EVENTS_FILE
    reviewed = load_reviewed_events(events_path) if Path(events_path).exists() else None
    report = run_quality_checks(store, reviewed_events=reviewed)
    report_path = args.report or DEFAULT_REPORT_FILE
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report.to_markdown(), encoding="utf-8")

    for check in report.checks:
        print(f"[{check.status.upper():4}] {check.name:<24} {check.summary}")
    counts = report.counts()
    print()
    print(
        f"Overall: {report.status.upper()} "
        f"({counts['pass']} pass, {counts['warn']} warn, {counts['fail']} fail)"
    )
    print(f"Report written to {report_path}")
    return EXIT_OK if report.status != "fail" else EXIT_ERROR


def cmd_info(args: argparse.Namespace) -> int:
    root = args.data_dir or DEFAULT_DATA_DIR
    store = ParquetStore(root)
    if not store.exists("bars"):
        print(f"No data found in {root}. Run `quant data sync` first.", file=sys.stderr)
        return EXIT_ERROR
    portal = DataPortal(store)
    info = portal.summary()
    print(f"Data directory : {root}")
    print(f"Stocks         : {info['n_symbols']} symbols, {info['n_bars']:,} bars")
    print(f"Bar range      : {info['first_bar_date']} .. {info['last_bar_date']}")
    index_bars = store.read("index_bars")
    for name, grp in index_bars.groupby("index", sort=True):
        print(
            f"Index {name:<8} : {len(grp):,} rows, {grp['date'].min().date()} .. {grp['date'].max().date()}"
        )
    actions = store.read("corporate_actions")
    if actions.empty:
        print("Actions        : none")
    else:
        counts = actions["type"].value_counts().to_dict()
        print(
            "Actions        : "
            + ", ".join(f"{count:,} {name}s" for name, count in sorted(counts.items()))
        )
    print(f"Bhavcopy       : {info['bhavcopy_sessions']} session(s) stored")
    print(
        "Tables         : "
        + ", ".join(f"{name} ({len(store.read(name)):,})" for name in store.tables())
    )
    return EXIT_OK


def cmd_pit(args):
    from quant.data.pit import build_pit

    try:
        result = build_pit(
            ParquetStore(args.data_dir or DEFAULT_DATA_DIR),
            args.start,
            args.end,
            args.output,
            size=args.size,
            lookback=args.lookback,
            buffer=args.buffer,
        )
    except OSError as exc:
        raise ConfigError(str(exc)) from exc
    print({k: v for k, v in result.items() if k != "checksums"})
    return EXIT_OK


def cmd_tri(args):
    from quant.data.sources.tri import sync_tri

    path = sync_tri(
        ParquetStore(args.data_dir or DEFAULT_DATA_DIR), args.start, args.end
    )
    print(f"Verified daily TRI: {path}")
    return EXIT_OK


def cmd_readiness(args):
    import json

    from quant.ops.environment import readiness

    try:
        print(json.dumps(readiness(development=args.development), indent=2))
    except OSError as exc:
        raise ConfigError(str(exc)) from exc
    return EXIT_OK


def cmd_walk_forward(args):
    from quant.m51.validation import validate

    try:
        validate(args.output, robustness=False)
    except OSError as exc:
        raise ConfigError(str(exc)) from exc
    return EXIT_OK


def cmd_backtest(args):
    from quant.m51.basket import experiment

    try:
        experiment(
            args.config,
            args.data_dir or DEFAULT_DATA_DIR,
            args.output,
            rights=args.rights,
        )
    except OSError as exc:
        raise ConfigError(str(exc)) from exc
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command in ("data", "backtest"):
            root = (args.data_dir or DEFAULT_DATA_DIR).resolve()
            if root.is_relative_to(DEFAULT_DATA_DIR.resolve()) or args.func in (
                cmd_sync,
                cmd_pit,
            ):
                raise ConfigError(
                    "Shared and mixed-year data operations are sealed. Use quant walk-forward or python -m quant.m51 for development."
                )
        return int(args.func(args))
    except (ConfigError, TableMissingError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
