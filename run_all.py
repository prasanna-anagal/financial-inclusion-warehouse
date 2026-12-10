"""Rebuild the whole project from nothing with one command.

Steps, in order: generate the raw data, load it into DuckDB, profile it, compare the profile
with the planted problems, build the warehouse, run the data quality tests, check the KPIs by hand, draw the schema.

Usage:
    python run_all.py
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

STEPS = [
    ("Generating raw data", ["src/generate_data.py", "--loans", "50000", "--out", "data/raw"]),
    ("Loading raw data", ["src/load_raw.py", "--raw", "data/raw", "--db", "data/warehouse.duckdb"]),
    ("Profiling raw data", ["src/profile_raw.py", "--db", "data/warehouse.duckdb"]),
    ("Comparing profile with planted problems", ["src/compare_with_seeds.py", "--raw", "data/raw", "--docs", "docs"]),
    ("Building the warehouse", ["src/build_warehouse.py", "--db", "data/warehouse.duckdb"]),
    ("Running tests, round 1", ["src/run_tests.py", "--rounds", "1"]),
    ("Running tests, round 2", ["src/run_tests.py", "--rounds", "2"]),
    ("Building the dashboard", ["src/build_dashboard.py", "--out", "docs/index.html"]),
    ("Checking KPIs by hand", ["src/hand_check.py"]),
    ("Drawing the schema", ["src/draw_schema.py", "--out", "docs/schema_diagram.svg"]),
]


def main():
    for title, args in STEPS:
        print(f"\n== {title} ==", flush=True)
        result = subprocess.run([sys.executable] + args, cwd=HERE)
        if result.returncode != 0:
            sys.exit(f"Step failed: {title}")
    print("\nDone.")


if __name__ == "__main__":
    main()
