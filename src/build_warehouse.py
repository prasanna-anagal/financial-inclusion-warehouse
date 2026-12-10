"""Build the staging and star schema tables from the raw tables.

The SQL files in sql/ are run in file name order. Running this script again rebuilds
everything from the raw tables, so the result is repeatable.

Usage:
    python src/build_warehouse.py --db data/warehouse.duckdb
"""
import argparse
from pathlib import Path

import duckdb


def build(db_path, sql_dir="sql"):
    con = duckdb.connect(str(db_path))
    for path in sorted(Path(sql_dir).glob("0[1-9]_*.sql")):
        con.execute(path.read_text(encoding="utf-8"))
        print("ran", path.name)
    print()
    for schema in ("staging", "dw"):
        tables = con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = ? ORDER BY 1", [schema]).fetchall()
        for (t,) in tables:
            n = con.execute(f"SELECT count(*) FROM {schema}.{t}").fetchone()[0]
            print(f"{schema}.{t}: {n:,}")
    return con


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/warehouse.duckdb")
    ap.add_argument("--sql", default="sql")
    args = ap.parse_args()
    build(args.db, args.sql).close()
