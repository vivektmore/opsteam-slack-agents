"""CLI entry point for Swanvik Ops Team."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from ops_team.api import create_app
from ops_team.bootstrap import bootstrap
from ops_team.config import Settings
from ops_team.eval_runner import (
    DEFAULT_RESULTS_PATH,
    DEFAULT_SCENARIOS_PATH,
    run_eval_suite,
    save_eval_results,
)
from ops_team.orchestrator import configure_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ops-team", description="Swanvik Ops Team CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="Run the FastAPI server")
    sub.add_parser("bootstrap", help="Run migrations, role setup, and KB seed")

    ev = sub.add_parser("eval", help="Run 20-scenario multi-agent routing & approval evals")
    ev.add_argument("--offline", action="store_true")
    ev.add_argument("--live", action="store_true")
    ev.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS_PATH)
    ev.add_argument("--output", type=Path, default=DEFAULT_RESULTS_PATH)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level)

    if args.command == "bootstrap":
        bootstrap(settings)
        return 0
    if args.command == "serve":
        uvicorn.run(
            create_app(settings=settings),
            host=settings.host,
            port=settings.port,
            log_config=None,
        )
        return 0
    if args.command == "eval":
        offline = not args.live
        report = run_eval_suite(scenarios_path=args.scenarios, offline=offline, settings=settings)
        save_eval_results(report, args.output)
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
        return 0 if report["passed"] == report["total"] else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
