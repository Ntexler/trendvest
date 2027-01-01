"""Re-decide the kind of every saved 'why it moved' day with the combined Jev rule, without fetching anything again.

Reads results/<market>/why.json, and for each day that has headlines and no official report or linked chain event,
asks classify() (Jev with its guards; the keyword rules when Jev is off or fails). Then the site's copy (map/site/data/<market>.json) gets the new days. Days Jev already answered for the same
headlines are not asked again (results/<market>/why_jev_cache.json), so a rerun costs nothing.

    TYPESAFE_VIA_PROXY=1 python -m research.decide.reclassify [market ...]
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

from research.decide.why_kind import classify, client
from research.supply_chain.why import kind as rules_kind

BASE = Path(__file__).parents[1] / "supply_chain"
MARKETS = ["ai", "chips", "energy", "medical", "minerals", "robotics"]


def main(markets: list[str]) -> None:
    for mk in markets:
        f = BASE / "results" / mk / "why.json"
        cf = f.with_name("why_jev_cache.json")
        cache = json.loads(cf.read_text()) if cf.exists() else {}
        names = {r["id"]: r["name"].split(" (")[0] for r in csv.DictReader(
            line for line in (BASE / "data" / mk / "companies.csv").open() if not line.startswith("#"))}
        W = json.loads(f.read_text())
        n = {"jev": 0, "rules": 0, "changed": 0}
        for cid, moves in W.items():
            for m in moves:
                if m.get("earnings") or (m.get("event") or {}).get("linked") or not m.get("news"):
                    continue
                rk = rules_kind(m["news"])
                key = hashlib.sha1(json.dumps([names.get(cid, cid), [h["t"] for h in m["news"]]]).encode()).hexdigest()
                c = cache.get(key) or classify(names.get(cid, cid), m["news"], rk)
                if c["source"] == "jev":
                    cache[key] = c
                    m["kind_by"] = {k: c[k] for k in ("source", "confidence", "about", "tone", "rules_kind")}
                else:
                    m.pop("kind_by", None)
                n["changed"] += m.get("kind") != c["kind"]
                m["kind"] = c["kind"]
                n[c["source"]] += 1
        f.write_text(json.dumps(W, ensure_ascii=False))
        site = BASE / "map" / "site" / "data" / f"{mk}.json"          # the site's copy: only each company's 'why' changes
        if site.exists():
            S = json.loads(site.read_text())
            for node in S["nodes"]:
                if node["id"] in W:
                    node["why"] = W[node["id"]]
            site.write_text(json.dumps(S, ensure_ascii=False))
        cf.write_text(json.dumps(cache, ensure_ascii=False))
        print(mk, n, "| Jev", "on" if client().enabled else "off", "| stopped" if client().tripped else "")


if __name__ == "__main__":
    main(sys.argv[1:] or MARKETS)
