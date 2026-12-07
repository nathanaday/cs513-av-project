"""What runs inside a lab job: `python -m otterlab.jobs serve [--render]` or `... drive FILE LABEL SERVER_JOB [--record] [--hud]`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import drive, server


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="otterlab.jobs")
    jobs = parser.add_subparsers(dest="job", required=True)
    serve = jobs.add_parser("serve")
    serve.add_argument("--render", action="store_true")
    driving = jobs.add_parser("drive")
    driving.add_argument("scenario_file", type=Path)
    driving.add_argument("scenario_label")
    driving.add_argument("server_job_id")
    driving.add_argument("--record", action="store_true")
    driving.add_argument("--hud", action="store_true")
    args = parser.parse_args(argv)
    if args.job == "serve":
        return server.serve(args.render)
    return drive.drive(args.scenario_file, args.scenario_label, args.server_job_id, args.record, args.hud)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
