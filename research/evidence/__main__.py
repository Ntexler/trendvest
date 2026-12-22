"""Run from repository root. All commands write JSON to stdout only."""

import argparse
import hashlib
import json
from pathlib import Path

from . import graph, monthly, study, timing, twin
from .record import freeze

ROOT = Path(__file__).resolve().parents[1]


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject(value):
    raise ValueError(f"non-finite JSON value: {value}")


def audit():
    chips = ROOT / "supply_chain/data/chips"
    paths = [
        ROOT / "twin_live/ledger.csv",
        ROOT / "supply_chain/results/chips/shock_pairs.csv",
        *(
            chips / n
            for n in ("edges.csv", "earnings.json", "prices_weekly.json", "market.json", "pulses.json")
        ),
        *sorted((ROOT / "supply_chain/data").glob("*/companies.csv")),
    ]
    return {
        "mode": "retrospective_diagnostics_only",
        "inputs_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths
        },
        "graph": graph.audit(ROOT),
        "twin": twin.audit(ROOT),
        "monthly": monthly.audit(ROOT),
        "timing": timing.audit(ROOT),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("audit", help="Check the stored research snapshot")
    for name, help_text in (
        ("inspect", "Freeze a single release with versioned sources"),
        ("links", "Return eligible relationships for one issuer at decision time"),
        ("study", "Run the 60-session earnings or 20-session text experiment"),
        ("twin", "Compare filtered and unfiltered paper positions"),
    ):
        commands.add_parser(name, help=help_text).add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "audit":
            output = audit()
        else:
            data = args.file.read_bytes()
            doc = json.loads(data, object_pairs_hook=_unique, parse_constant=_reject)
            if args.command == "inspect":
                result = freeze(doc)
            elif args.command == "links":
                result = graph.neighbours_at(**doc)
            elif args.command == "study":
                result = study.replay(**doc)
            else:
                result = twin.replay(pairs=twin.pair_segments(ROOT), **doc)
            output = {
                "mode": "offline_research",
                "input_sha256": hashlib.sha256(data).hexdigest(),
                "result": result,
            }
        print(json.dumps(output, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False))
    except (OSError, KeyError, ValueError, TypeError, OverflowError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
