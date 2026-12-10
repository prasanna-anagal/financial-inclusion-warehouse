"""Load the raw source files into DuckDB without changing them.

Every column is loaded as text, to keep format problems visible and nothing is
silently converted. Cleaning and typing happen later in the SQL models.

Usage:
    python src/load_raw.py --raw data/raw --db data/warehouse.duckdb
"""
import argparse
from pathlib import Path

import duckdb

SOURCES = {
    "loan_master": "loan_master.csv",
    "core_loan_months": "core_loan_months.csv",
    "branch_cash_ledger": "branch_cash_ledger.csv",
    "gateway_payments": "gateway_payments.csv",
    "branches": "branches.csv",
}


def load(raw_dir, db_path):
    raw_dir = Path(raw_dir)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for table, filename in SOURCES.items():
        path = (raw_dir / filename).as_posix()
        con.execute(f"DROP TABLE IF EXISTS raw.{table}")
        con.execute(f"CREATE TABLE raw.{table} AS SELECT * FROM read_csv('{path}', all_varchar = true, header = true)")
        rows = con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]
        print(f"raw.{table}: {rows:,} rows")
    return con


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--db", default="data/warehouse.duckdb")
    args = ap.parse_args()
    load(args.raw, args.db).close()
