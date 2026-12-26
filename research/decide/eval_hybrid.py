"""Does the combined rule (Jev + two guards) beat plain Jev and the keyword rules?

1. The same 200 days as eval_why.py (seed 7): accuracy of rules / plain Jev / combined on the 58 labelled disagreement
   days (data/why_labels.csv), and how many of the days where rules and plain Jev agreed the combined rule changes.
2. A fresh sample (seed 11, other days): every day where the combined rule and the rules disagree is written to
   results/jev_hybrid_fresh.csv for a reader to judge - the guards were tuned on part 1, so part 2 is the fair test.

    TYPESAFE_VIA_PROXY=1 python -m research.decide.eval_hybrid
"""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from research.decide.eval_why import OUT, days
from research.decide.why_kind import classify, client
from research.supply_chain.why import kind as rules_kind

LABELS = Path(__file__).parent / "data" / "why_labels.csv"


def run(sample):
    rows = []
    for market, cid, name, m in sample:
        rk = rules_kind(m["news"])
        c = classify(name, m["news"], rk, client())
        if c["source"] == "jev":
            rows.append({"company": name, "date": m["date"], "move": m.get("ret"), "rules": rk, "plain": c["jev_plain"],
                         "combined": c["kind"], "results": c["results"], "material": c["material"], "about": c["about"],
                         "headlines": " | ".join(h["t"] for h in m["news"][:5])})
    return rows


def main() -> None:
    D = days()
    a = D[:]
    random.Random(7).shuffle(a)
    part1 = run(a[:200])
    lab = {(r["company"], r["date"]): r["label"] for r in csv.DictReader(line for line in LABELS.open() if not line.startswith("#"))}
    L = [r for r in part1 if (r["company"], r["date"]) in lab]
    acc = {k: round(sum(r[k] == lab[(r["company"], r["date"])] for r in L) / len(L) * 100, 1) for k in ("rules", "plain", "combined")}
    agreed = [r for r in part1 if r["rules"] == r["plain"]]
    changed = [r for r in agreed if r["combined"] != r["plain"]]
    seen = {(x[1], x[3]["date"]) for x in a[:200]}
    b = [x for x in D if (x[1], x[3]["date"]) not in seen]
    random.Random(11).shuffle(b)
    part2 = run(b[:150])
    dis = [r for r in part2 if r["rules"] != r["combined"]]
    with (OUT / "jev_hybrid_fresh.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(dis[0]) + ["label"] if dis else ["empty"])
        w.writeheader()
        w.writerows(dis)
    res = {"part1_labelled_days": len(L), "part1_accuracy_pct": acc, "part1_agreed_days": len(agreed),
           "part1_agreed_changed_by_combined": [(r["company"], r["date"], r["plain"], "->", r["combined"]) for r in changed],
           "part2_answered": len(part2), "part2_combined_vs_rules_disagree": len(dis),
           "part2_kinds": {k: {m: sum(r[k] == m for r in part2) for m in ("report", "analyst", "deal", "regulation", "news")} for k in ("rules", "combined")},
           "calls": client().calls, "fallbacks": client().failures}
    (OUT / "jev_hybrid.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
