"""Check three KPI values by hand, independently of the pipeline.

The values are recomputed directly from the raw core_loan_months.csv file using only the csv and
decimal modules, with no DuckDB, no staging tables and no cleaning code. The result is then
compared with the value stored in the warehouse.

Usage:
    python src/hand_check.py --raw data/raw --db data/warehouse.duckdb
"""
import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import duckdb

CHECK_MONTHS = ["2026-03-31", "2025-06-30"]


def hand_values(path, month_end):
    outstanding = par30 = par90 = due = paid = Decimal(0)
    rows = 0
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["month_end"] != month_end:
                continue
            rows += 1
            due += Decimal(row["amount_due_inr"])
            paid += Decimal(row["amount_paid_inr"])
            if row["status"] == "ACTIVE":
                amount = Decimal(row["outstanding_principal_inr"])
                dpd = int(row["days_past_due"])
                outstanding += amount
                if dpd > 30:
                    par30 += amount
                if dpd > 90:
                    par90 += amount
    pct = lambda a, b: (Decimal(100) * a / b)
    return rows, {"PAR30": pct(par30, outstanding), "PAR90": pct(par90, outstanding), "Collection efficiency": pct(paid, due)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--db", default="data/warehouse.duckdb")
    a = ap.parse_args()
    con = duckdb.connect(a.db, read_only=True)
    lines = ["| Month-end | KPI | Recomputed from raw file | Warehouse value | Match |", "| --- | --- | ---: | ---: | --- |"]
    all_match = True
    for m in CHECK_MONTHS:
        rows, hand = hand_values(Path(a.raw) / "core_loan_months.csv", m)
        w = con.execute("SELECT par30_pct, par90_pct, collection_efficiency_pct FROM dw.kpi_portfolio_summary WHERE month_end = ?", [m]).fetchone()
        wh = {"PAR30": Decimal(str(w[0])), "PAR90": Decimal(str(w[1])), "Collection efficiency": Decimal(str(w[2]))}
        for k, v in hand.items():
            rounded = v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ok = abs(rounded - wh[k]) <= Decimal("0.01")
            all_match &= ok
            lines.append(f"| {m} | {k} | {v:.4f}% ({rows:,} rows read) | {wh[k]}% | {'Yes' if ok else 'No'} |")
    lines += ["", "All values match." if all_match else "At least one value does not match."]
    text = chr(10).join(lines)
    (Path(a.raw).parent.parent / "docs" / "hand_check_result.md").write_text(text + chr(10), encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
