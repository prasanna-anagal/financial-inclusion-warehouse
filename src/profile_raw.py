"""Profile the raw tables and list the data problems that can be found from the data alone.

This script does not read the list of seeded problems. It writes its findings to
docs/profile_findings.json and docs/profiling_report.md.

Usage:
    python src/profile_raw.py --db data/warehouse.duckdb
"""
import argparse
import json
from pathlib import Path

import duckdb

findings = []
report = []


def say(text=""):
    report.append(text)


def add(code, table, description, count, evidence=""):
    findings.append(dict(code=code, table=table, description=description, count=int(count), evidence=evidence))
    say(f"- {description}: {int(count):,}" + (f" ({evidence})" if evidence else ""))


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def table_overview(con):
    say("## Table overview")
    say()
    say("| Table | Rows | Columns with empty values |")
    say("| --- | ---: | --- |")
    for (t,) in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'raw' ORDER BY 1").fetchall():
        cols = [r[0] for r in con.execute(f"SELECT column_name FROM information_schema.columns WHERE table_schema='raw' AND table_name='{t}'").fetchall()]
        rows = one(con, f"SELECT count(*) FROM raw.{t}")
        empties = []
        for c in cols:
            n = one(con, f"SELECT count(*) FROM raw.{t} WHERE {c} IS NULL OR trim({c}) = ''")
            if n:
                empties.append(f"{c} ({n:,})")
        say(f"| {t} | {rows:,} | {', '.join(empties) if empties else 'none'} |")
    say()


def duplicates(con):
    say("## Duplicates")
    say()
    n = one(con, "SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM raw.loan_master)) FROM raw.loan_master")
    if n:
        add("DUP_LOAN_ROWS", "loan_master", "Exact duplicate rows in the loan master", n)
    n = one(con, "SELECT count(*) - count(DISTINCT loan_id) FROM raw.loan_master")
    say(f"- Loan identifiers repeated in the loan master: {n:,}")
    for table, key, code in [("gateway_payments", "gateway_ref", "DUP_GATEWAY_REF"), ("branch_cash_ledger", "receipt_no", "DUP_LEDGER_REF")]:
        n = one(con, f"SELECT count(*) - count(DISTINCT {key}) FROM raw.{table}")
        if n:
            add(code, table, f"Repeated payment references in {table}", n)
    n = one(con, "SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT loan_id, month_end FROM raw.core_loan_months)) FROM raw.core_loan_months")
    say(f"- Repeated loan and month combinations in the core snapshot: {n:,}")
    say()


def categories(con):
    say("## Spelling and format variations")
    say()
    states = con.execute("SELECT state, count(*) FROM raw.loan_master GROUP BY 1 ORDER BY 2 DESC").fetchall()
    valid = {r[0] for r in con.execute("SELECT DISTINCT state FROM raw.branches").fetchall()}
    bad = [(s, c) for s, c in states if s not in valid]
    say("State values in the loan master: " + ", ".join(f"{s} ({c:,})" for s, c in states))
    if bad:
        add("STATE_SPELLING", "loan_master", "Loans whose state is not in the branch reference list", sum(c for _, c in bad),
            ", ".join(s for s, _ in bad))
    n = one(con, "SELECT count(*) FROM raw.loan_master WHERE branch_code NOT IN (SELECT branch_code FROM raw.branches)")
    if n:
        add("BRANCH_CODE_FORMAT", "loan_master", "Loans whose branch code does not match the branch reference list exactly", n,
            "case or spacing differences")
    say()


def dates_and_amounts(con):
    say("## Dates and amounts")
    say()
    say("Date formats found: the loan master and the gateway export use year-month-day, and the branch cash ledger uses day-month-year.")
    n = one(con, "SELECT count(*) FROM raw.branch_cash_ledger WHERE try_strptime(receipt_date, '%d-%m-%Y') IS NULL")
    say(f"- Ledger dates that cannot be read as day-month-year: {n:,}")
    n = one(con, "SELECT count(*) FROM raw.gateway_payments WHERE try_cast(paid_on AS DATE) IS NULL")
    say(f"- Gateway dates that cannot be read as year-month-day: {n:,}")
    n = one(con, "SELECT count(*) FROM raw.gateway_payments WHERE try_cast(amount AS DOUBLE) <= 0") + \
        one(con, "SELECT count(*) FROM raw.branch_cash_ledger WHERE try_cast(amount_inr AS DOUBLE) <= 0")
    say(f"- Zero or negative payment amounts: {n:,}")
    lo, hi = con.execute("SELECT min(try_cast(disbursement_date AS DATE)), max(try_cast(disbursement_date AS DATE)) FROM raw.loan_master").fetchone()
    say(f"- Disbursement dates run from {lo} to {hi}.")
    say()

    say("### Average payment amount by month and source")
    say()
    rows = con.execute("""
        WITH g AS (SELECT strftime(try_cast(paid_on AS DATE), '%Y-%m') AS m, avg(try_cast(amount AS DOUBLE)) AS a
                   FROM raw.gateway_payments GROUP BY 1),
             l AS (SELECT strftime(try_strptime(receipt_date, '%d-%m-%Y'), '%Y-%m') AS m, avg(try_cast(amount_inr AS DOUBLE)) AS a
                   FROM raw.branch_cash_ledger GROUP BY 1)
        SELECT 'gateway', m, a, a / lag(a) OVER (ORDER BY m) AS ratio FROM g WHERE m >= '2023-04'
        UNION ALL
        SELECT 'branch ledger', m, a, a / lag(a) OVER (ORDER BY m) FROM l WHERE m >= '2023-04'
        ORDER BY 1, 2""").fetchall()
    step_month = None
    for src, m, a, r in rows:
        if r is not None and (r > 20 or r < 0.05):
            step_month = m
            table = "gateway_payments" if src == "gateway" else "branch_cash_ledger"
            affected = one(con, f"SELECT count(*) FROM raw.gateway_payments WHERE strftime(try_cast(paid_on AS DATE), '%Y-%m') >= '{m}'") if src == "gateway" else 0
            add("UNIT_STEP", table, f"Rows in the {src} source from {m} onward, where the average amount changes by a factor of {r:,.0f}",
                affected, "the amounts appear to switch from rupees to paise")
    say()
    return step_month


def references(con, step_month):
    say("## Relationships between tables")
    say()
    con.execute("CREATE OR REPLACE TEMP VIEW loans AS SELECT DISTINCT * FROM raw.loan_master")
    divisor = f"CASE WHEN strftime(try_cast(paid_on AS DATE), '%Y-%m') >= '{step_month}' THEN 100.0 ELSE 1.0 END" if step_month else "1.0"
    con.execute(f"""
        CREATE OR REPLACE TEMP VIEW payments AS
        SELECT 'ledger' AS source, receipt_no AS ref, loan_id, try_strptime(receipt_date, '%d-%m-%Y')::DATE AS paid_on,
               try_cast(amount_inr AS DOUBLE) AS amount_inr
        FROM raw.branch_cash_ledger
        UNION ALL
        SELECT 'gateway', gateway_ref, loan_id, try_cast(paid_on AS DATE),
               try_cast(amount AS DOUBLE) / ({divisor})
        FROM raw.gateway_payments""")
    n = one(con, "SELECT count(*) FROM payments WHERE loan_id NOT IN (SELECT loan_id FROM loans)")
    add("ORPHAN_PAYMENTS", "payments", "Payments whose loan number is not in the loan master", n)
    n = one(con, "SELECT count(*) FROM payments p JOIN loans l USING (loan_id) WHERE p.paid_on < try_cast(l.disbursement_date AS DATE)")
    add("PAYMENT_BEFORE_DISBURSEMENT", "payments", "Payments dated before the loan was disbursed", n)
    n = one(con, """SELECT count(*) FROM payments p JOIN loans l USING (loan_id)
                    WHERE p.amount_inr > 0.25 * try_cast(l.principal_inr AS DOUBLE)""")
    add("OVERSIZED_PAYMENT", "payments", "Single payments larger than a quarter of the loan principal", n,
        "an instalment is normally well below this share")
    n = one(con, """
        WITH m AS (SELECT loan_id, median(amount_inr) AS med, count(*) AS n FROM payments GROUP BY 1)
        SELECT count(*) FROM payments p JOIN m USING (loan_id) WHERE m.n >= 5 AND p.amount_inr > 5 * m.med""")
    add("PAYMENT_FAR_ABOVE_LOAN_NORM", "payments", "Payments more than five times the median payment of the same loan", n,
        "likely keying errors")
    row = con.execute("""
        WITH p AS (SELECT ref, any_value(loan_id) AS loan_id, any_value(paid_on) AS paid_on, any_value(amount_inr) AS amount_inr
                   FROM payments GROUP BY ref),
             last AS (SELECT loan_id, max(try_cast(month_end AS DATE)) AS last_month,
                             arg_max(status, try_cast(month_end AS DATE)) AS last_status
                      FROM raw.core_loan_months GROUP BY 1)
        SELECT count(*), coalesce(sum(p.amount_inr), 0) FROM p JOIN last USING (loan_id)
        WHERE p.paid_on > last.last_month AND last.last_status = 'WRITTEN_OFF'""").fetchone()
    add("RECOVERY_AFTER_WRITE_OFF", "payments", "Payments received after the loan's last snapshot row, on loans already written off", row[0],
        f"worth {row[1]:,.0f} rupees; these are recoveries that the monthly snapshot does not carry")
    n = one(con, "SELECT count(*) FROM raw.core_loan_months WHERE loan_id NOT IN (SELECT loan_id FROM loans)")
    say(f"- Core snapshot rows whose loan is not in the loan master: {n:,}")
    say()


def completeness(con):
    say("## Completeness by branch and month")
    say()
    rows = con.execute("""
        WITH l AS (SELECT DISTINCT loan_id, upper(trim(branch_code)) AS branch FROM raw.loan_master),
             c AS (SELECT l.branch, strftime(try_cast(m.month_end AS DATE), '%Y-%m') AS month, count(*) AS n
                   FROM raw.core_loan_months m JOIN l USING (loan_id) GROUP BY 1, 2),
             grid AS (SELECT b.branch, strftime(d, '%Y-%m') AS month
                      FROM (SELECT DISTINCT branch FROM l) b,
                           generate_series(DATE '2023-04-01', DATE '2026-03-01', INTERVAL 1 MONTH) AS t(d)),
             j AS (SELECT g.branch, g.month, coalesce(c.n, 0) AS n FROM grid g LEFT JOIN c USING (branch, month)),
             k AS (SELECT *, lag(n) OVER (PARTITION BY branch ORDER BY month) AS prev,
                              lead(n) OVER (PARTITION BY branch ORDER BY month) AS nxt FROM j)
        SELECT branch, month, n, prev, nxt FROM k WHERE n < 0.2 * least(prev, nxt) ORDER BY 1, 2""").fetchall()
    for branch, month, n, prev, nxt in rows:
        add("MISSING_BRANCH_MONTH", "core_loan_months", f"Branch {branch} has {n} snapshot rows in {month}, against {prev} before and {nxt} after", 1)
    if not rows:
        say("- No branch has an unexpected gap in monthly snapshot rows.")
    say()


def reconciliation(con):
    say("## Agreement between the core snapshot and the payment files")
    say()
    row = con.execute("""
        WITH core AS (SELECT sum(try_cast(amount_paid_inr AS DOUBLE)) AS t FROM raw.core_loan_months),
             tx AS (SELECT sum(amount_inr) AS t FROM payments)
        SELECT core.t, tx.t FROM core, tx""").fetchone()
    say(f"Core snapshot total paid: {row[0]:,.0f}. Payment files total (units adjusted): {row[1]:,.0f}. Difference: {row[1] - row[0]:,.0f} ({100 * (row[1] - row[0]) / row[0]:.2f}%).")
    say()
    row2 = con.execute("""
        WITH tx AS (SELECT ref, any_value(amount_inr) AS a FROM payments GROUP BY ref)
        SELECT sum(a) FROM tx""").fetchone()
    say(f"After counting each payment reference once, the payment files total {row2[0]:,.0f}, a difference of {row2[0] - row[0]:,.0f} ({100 * (row2[0] - row[0]) / row[0]:.2f}%).")
    say()
    say("Months with the largest difference:")
    say()
    say("| Month | Core | Payment files | Difference |")
    say("| --- | ---: | ---: | ---: |")
    for m, c, t in con.execute("""
        WITH core AS (SELECT strftime(try_cast(month_end AS DATE), '%Y-%m') AS m, sum(try_cast(amount_paid_inr AS DOUBLE)) AS t
                      FROM raw.core_loan_months GROUP BY 1),
             tx AS (SELECT strftime(paid_on, '%Y-%m') AS m, sum(amount_inr) AS t FROM payments GROUP BY 1)
        SELECT core.m, core.t, tx.t FROM core JOIN tx USING (m) ORDER BY abs(tx.t - core.t) DESC LIMIT 5""").fetchall():
        say(f"| {m} | {c:,.0f} | {t:,.0f} | {t - c:,.0f} |")
    say()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/warehouse.duckdb")
    ap.add_argument("--docs", default="docs")
    a = ap.parse_args()
    con = duckdb.connect(a.db)
    say("# Profile of the raw data")
    say()
    say("This report is produced by `src/profile_raw.py`. It looks only at the raw tables.")
    say()
    table_overview(con)
    duplicates(con)
    categories(con)
    step = dates_and_amounts(con)
    references(con, step)
    completeness(con)
    reconciliation(con)
    docs = Path(a.docs)
    docs.mkdir(exist_ok=True)
    (docs / "profile_findings.json").write_text(json.dumps(findings, indent=2), encoding="utf-8")
    (docs / "profiling_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()
