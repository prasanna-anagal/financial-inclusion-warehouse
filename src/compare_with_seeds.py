"""Compare the profiling findings with the list of problems planted by the generator.

This is the only script that reads seeded_problems.json. Run it after profile_raw.py.

Usage:
    python src/compare_with_seeds.py --raw data/raw --docs docs
"""
import argparse
import json
from pathlib import Path

# Which profiling finding codes correspond to each planted problem.
MAPPING = {
    "S1": ["DUP_GATEWAY_REF", "DUP_LEDGER_REF"],
    "S2": ["DUP_LOAN_ROWS"],
    "S3": ["MISSING_BRANCH_MONTH"],
    "S4": ["UNIT_STEP"],
    "S5": ["PAYMENT_BEFORE_DISBURSEMENT"],
    "S6": ["ORPHAN_PAYMENTS"],
    "S7": ["BRANCH_CODE_FORMAT"],
    "S8": ["STATE_SPELLING"],
    "S9": ["PAYMENT_FAR_ABOVE_LOAN_NORM"],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--docs", default="docs")
    a = ap.parse_args()
    seeded = json.loads((Path(a.raw) / "seeded_problems.json").read_text(encoding="utf-8"))
    found = {f["code"]: f for f in json.loads((Path(a.docs) / "profile_findings.json").read_text(encoding="utf-8"))}

    lines = ["# Planted problems compared with profiling findings", "",
             "The profile was produced without access to the planted list. This table compares the two afterwards.", "",
             "| ID | Planted problem | Rows planted | Rows flagged by the profile | Result |",
             "| --- | --- | ---: | ---: | --- |"]
    used = set()
    for s in seeded:
        codes = [c for c in MAPPING.get(s["id"], []) if c in found]
        used.update(codes)
        flagged = sum(found[c]["count"] for c in codes)
        if s["id"] == "S3":
            result = "Found" if codes else "Not found"
            flagged_text = "1 branch-month"
        else:
            if codes and flagged >= 0.99 * s["rows_affected"]:
                result = "Found"
            elif codes and flagged >= 0.9 * s["rows_affected"]:
                result = f"Found, with a small shortfall ({flagged} of {s['rows_affected']})"
            else:
                result = "Partly found" if codes else "Not found"
            flagged_text = f"{flagged:,}"
        lines.append(f"| {s['id']} | {s['problem']} | {s['rows_affected']:,} | {flagged_text} | {result} |")
    lines += ["",
              "Flagged counts can exceed planted counts slightly, because a planted row that was later duplicated is counted twice.", ""]
    extra = [f for c, f in found.items() if c not in used]
    if extra:
        lines += ["## Findings that were not planted", ""]
        for f in extra:
            lines.append(f"- {f['description']}: {f['count']:,}" + (f" ({f['evidence']})." if f["evidence"] else "."))
        lines.append("")
    text = "\n".join(lines)
    (Path(a.docs) / "seed_comparison.md").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
