"""Run the data quality tests and write docs/test_results.md.

Usage:
    python src/run_tests.py --db data/warehouse.duckdb --raw data/raw --rounds 1
    python src/run_tests.py --db data/warehouse.duckdb --raw data/raw --rounds 2
"""
import argparse
import json
from pathlib import Path

import duckdb

from data_quality_tests import RAW_VIEWS, SEED_TESTS, TESTS


def count(con, sql):
    return con.execute(f"SELECT count(*) FROM ({sql}) AS failing").fetchone()[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/warehouse.duckdb")
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--docs", default="docs")
    ap.add_argument("--rounds", type=int, default=2, help="1 runs round 1 only, 2 runs both rounds")
    a = ap.parse_args()

    con = duckdb.connect(a.db, read_only=True)
    con.execute(RAW_VIEWS)
    results = {}
    for tid, rnd, name, rule, raw_sql, final_sql in TESTS:
        if rnd > a.rounds:
            continue
        raw_n = count(con, raw_sql) if raw_sql else None
        final_n = count(con, final_sql) if final_sql else None
        results[tid] = dict(round=rnd, name=name, rule=rule, raw=raw_n, final=final_n)

    seeded = json.loads((Path(a.raw) / "seeded_problems.json").read_text(encoding="utf-8"))

    def cell(v):
        return "not applicable" if v is None else f"{v:,}"

    out = [f"# Data quality test results (rounds 1 to {a.rounds})", "",
           "A test passes when it returns no failing rows. The raw column shows how many rows break the rule in the source data. "
           "The final column shows the same rule on the cleaned tables.", "",
           "| Test | Round | Rule | Failing rows, raw | Failing rows, final | Final result |",
           "| --- | ---: | --- | ---: | ---: | --- |"]
    for tid, r in results.items():
        final_result = "not applicable" if r["final"] is None else ("Pass" if r["final"] == 0 else "Fail")
        out.append(f"| {tid} {r['name']} | {r['round']} | {r['rule']} | {cell(r['raw'])} | {cell(r['final'])} | {final_result} |")
    n_pass = sum(1 for r in results.values() if r["final"] == 0)
    n_final = sum(1 for r in results.values() if r["final"] is not None)
    out += ["", f"Tests defined: {len(results)}. Tests run on the final layer: {n_final}, of which {n_pass} pass.", ""]

    out += ["## Planted problems and the tests that flagged them", "",
            "| ID | Planted problem | Specific test | Failing rows in raw data | Flagged |", "| --- | --- | --- | ---: | --- |"]
    for s in seeded:
        tests = [t for t in SEED_TESTS[s["id"]] if t in results]
        if not tests:
            out.append(f"| {s['id']} | {s['problem']} | none yet | 0 | No |")
            continue
        counts = ", ".join(f"{t}: {results[t]['raw'] or 0:,}" for t in tests)
        flagged = any(results[t]["raw"] for t in tests)
        out.append(f"| {s['id']} | {s['problem']} | {', '.join(tests)} | {counts} | {'Yes' if flagged else 'No'} |")
    out += ["", "Failing row counts can be slightly higher than the planted counts, because a planted row that was later duplicated is counted twice.", ""]
    text = "\n".join(out)
    if a.rounds == 2:
        payload = {"tests": [dict(id=t, **r) for t, r in results.items()], "seeds": []}
        for sd in seeded:
            ids = [t for t in SEED_TESTS[sd["id"]] if t in results]
            first = [t for t in ids if results[t]["round"] == 1]
            payload["seeds"].append(dict(
                id=sd["id"], problem=sd["problem"], planted=sd.get("rows_affected"), tests=ids,
                failing={t: results[t]["raw"] for t in ids},
                found_round1=any(results[t]["raw"] for t in first),
                found_final=any(results[t]["raw"] for t in ids)))
        (Path(a.docs) / "test_results.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    name = "test_results.md" if a.rounds == 2 else f"test_results_round{a.rounds}.md"
    (Path(a.docs) / name).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
