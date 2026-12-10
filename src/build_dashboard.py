"""Build the single-file dashboard, docs/index.html.

Reads the warehouse KPI tables and the test results and writes one HTML file with the data embedded.
The key observations on the first tab are generated here from the same tables.

Usage:
    python src/build_dashboard.py --db data/warehouse.duckdb --out docs/index.html
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import duckdb

RAMP_END = "2023-10"          # months before this are the ramp-up from an empty book
SEASONED_UNTIL = "2025-03"    # cohorts disbursed up to here have at least a year on book


def rows(con, sql):
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, [float(v) if hasattr(v, "as_tuple") else (v.isoformat() if isinstance(v, date) else v) for v in r])) for r in cur.fetchall()]


def crore(x, digits=1):
    return f"{x / 1e7:,.{digits}f} crore"


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def mname(m):
    return f"{MONTHS[int(m[5:]) - 1]} {m[:4]}"


def build_payload(con, docs):
    branches = rows(con, "SELECT branch_key, branch_code, branch_name, state FROM dw.dim_branch ORDER BY branch_key")
    products = rows(con, "SELECT product_key, product_code, product_name FROM dw.dim_product ORDER BY product_key")
    summary = rows(con, """SELECT s.month_label AS m, outstanding_inr AS out, par30_pct AS par30, par90_pct AS par90,
        collection_efficiency_pct AS ce, active_loans AS active, written_off_loans AS wo, s.branches_reporting AS br,
        d.digital_share_value_pct AS dsv, d.digital_share_count_pct AS dsc, d.digital_value_mom_pct AS mom,
        d.digital_value_yoy_pct AS yoy, d.digital_share_mom_points AS smom, d.digital_share_yoy_points AS syoy,
        d.is_ramp_up AS ramp, d.digital_value_inr AS dval, d.total_value_inr AS tval
        FROM dw.kpi_portfolio_summary s JOIN dw.kpi_digital_monthly d USING (month_label) ORDER BY 1""")
    by_branch = rows(con, """SELECT month_label AS m, branch_key AS b, sum(outstanding_inr) AS out, sum(par30_inr) AS p30,
        sum(par90_inr) AS p90, sum(due_inr) AS due, sum(paid_inr) AS paid
        FROM dw.kpi_portfolio_monthly GROUP BY 1, 2 ORDER BY 1, 2""")
    vintage = rows(con, """SELECT cohort_month AS c, product_key AS p, months_on_book AS a, loans AS n,
        disbursed_inr AS dis, repaid_inr AS rep FROM dw.kpi_vintage ORDER BY 1, 2, 3""")
    cohort = rows(con, "SELECT branch_key AS b, cohort_month AS c, loans AS n, written_off_loans AS w FROM dw.kpi_cohort_quality ORDER BY 1, 2")
    channels = rows(con, """SELECT month_label AS m, channel_code AS ch, payments AS n, value_inr AS v, average_payment_inr AS avg
        FROM dw.kpi_payment_size_monthly ORDER BY 1, 2""")
    gaps = rows(con, """SELECT g.month_label AS m, b.branch_name AS branch, g.branch_key AS b FROM dw.data_gaps g
        JOIN dw.dim_branch b USING (branch_key) ORDER BY 1""")
    rejected = rows(con, "SELECT reject_reason AS reason, count(*) AS n, sum(amount_inr) AS v FROM staging.rejected_payments GROUP BY 1 ORDER BY 2 DESC")
    accepted = rows(con, "SELECT count(*) AS n, sum(amount_inr) AS v FROM dw.fact_repayment_txn")[0]
    snapshot_paid = rows(con, "SELECT sum(amount_paid_inr) AS v FROM dw.fact_loan_month")[0]["v"]
    after_wo = rows(con, """SELECT count(*) AS n, sum(t.amount_inr) AS v FROM dw.fact_repayment_txn t
        WHERE EXISTS (SELECT 1 FROM dw.fact_loan_month f WHERE f.loan_id = t.loan_id AND f.status = 'WRITTEN_OFF' AND f.month_end_key < t.date_key)""")[0]
    unreconciled = rows(con, """WITH p AS (SELECT loan_id, date_trunc('month', strptime(CAST(date_key AS VARCHAR), '%Y%m%d')) AS m, sum(amount_inr) AS a FROM dw.fact_repayment_txn GROUP BY 1, 2),
        c AS (SELECT loan_id, date_trunc('month', strptime(CAST(month_end_key AS VARCHAR), '%Y%m%d')) AS m, sum(amount_paid_inr) AS a FROM dw.fact_loan_month GROUP BY 1, 2)
        SELECT count(*) AS n FROM c LEFT JOIN p USING (loan_id, m) WHERE abs(coalesce(p.a, 0) - c.a) > 0.01""")[0]["n"]
    dpd = rows(con, """SELECT d.month_label AS m,
        sum(f.outstanding_principal_inr) AS total,
        sum(f.outstanding_principal_inr) FILTER (WHERE f.days_past_due BETWEEN 1 AND 30) AS b1,
        sum(f.outstanding_principal_inr) FILTER (WHERE f.days_past_due BETWEEN 31 AND 60) AS b2,
        sum(f.outstanding_principal_inr) FILTER (WHERE f.days_past_due BETWEEN 61 AND 90) AS b3,
        sum(f.outstanding_principal_inr) FILTER (WHERE f.days_past_due > 90) AS b4
        FROM dw.fact_loan_month f JOIN dw.dim_date d ON d.date_key = f.month_end_key
        WHERE f.status = 'ACTIVE' GROUP BY 1 ORDER BY 1""")
    state_digital = rows(con, """SELECT k.month_label AS m, b.state AS state, sum(k.value_inr) AS tv,
        sum(k.value_inr) FILTER (WHERE k.is_digital) AS dv
        FROM dw.kpi_collections_monthly k JOIN dw.dim_branch b USING (branch_key) GROUP BY 1, 2 ORDER BY 1, 2""")
    raw_counts = rows(con, """SELECT (SELECT count(*) FROM raw.loan_master) AS loan_master,
        (SELECT count(*) FROM raw.core_loan_months) AS core_months,
        (SELECT count(*) FROM raw.branch_cash_ledger) AS ledger,
        (SELECT count(*) FROM raw.gateway_payments) AS gateway,
        (SELECT count(*) FROM staging.loans) AS loans_clean,
        (SELECT count(*) FROM staging.rejected_payments) AS rejected""")[0]
    tests = json.loads((docs / "test_results.json").read_text(encoding="utf-8"))
    counts = rows(con, """SELECT (SELECT count(*) FROM dw.dim_loan) AS loans, (SELECT count(*) FROM dw.fact_loan_month) AS loan_months,
        (SELECT count(*) FROM dw.fact_repayment_txn) AS payments""")[0]
    return dict(branches=branches, products=products, summary=summary, byBranch=by_branch, vintage=vintage, cohort=cohort,
                channels=channels, gaps=gaps, rejected=rejected, accepted=accepted, snapshotPaid=snapshot_paid,
                afterWriteOff=after_wo, dpd=dpd, stateDigital=state_digital, rawCounts=raw_counts, unreconciledLoanMonths=unreconciled, tests=tests, counts=counts,
                rampEnd=RAMP_END, seasonedUntil=SEASONED_UNTIL)


def findings(P):
    """Key observations for the first tab. Each has a title, one headline figure and a short sentence."""
    out = []
    S = {r["m"]: r for r in P["summary"]}
    months = sorted(S)
    last = months[-1]
    L = S[last]
    pt = lambda x: f"{x:.2f}%"
    br = {b["branch_key"]: b for b in P["branches"]}

    ranked = sorted([r for r in P["byBranch"] if r["m"] == last], key=lambda r: -r["p90"] / r["out"])
    p90 = lambda r: 100 * r["p90"] / r["out"]
    top = ranked[0]
    out.append(dict(title=f"{br[top['b']]['branch_name']} has the most late loans", fig=pt(p90(top)), figlabel=f"PAR90, {mname(last)}",
        text=f"Loans over 90 days late, against {pt(L['par90'])} across all branches.", view="collections"))

    def quarter(c):
        y, m = int(c[:4]), int(c[5:])
        fy = y if m >= 4 else y - 1
        return f"{fy}-{(((m + 8) % 12) // 3) + 1}"
    qn = lambda q: {"1": "Apr to Jun", "2": "Jul to Sep", "3": "Oct to Dec", "4": "Jan to Mar"}[q[-1]]
    g = defaultdict(lambda: [0, 0])
    for r in P["cohort"]:
        if r["c"] <= SEASONED_UNTIL:
            g[(r["b"], quarter(r["c"]))][0] += r["n"]
            g[(r["b"], quarter(r["c"]))][1] += r["w"]
    tot_n = sum(v[0] for v in g.values())
    tot_w = sum(v[1] for v in g.values())

    def excess(item):
        """Z-score of a cohort quarter's write-off rate against the same branch's other quarters."""
        (b, q), (n, w) = item
        rest = [(n2, w2) for (b2, q2), (n2, w2) in g.items() if b2 == b and q2 != q]
        p0 = sum(w2 for _, w2 in rest) / sum(n2 for n2, _ in rest)
        return (w / n - p0) / (p0 * (1 - p0) / n) ** 0.5

    picks, seen = [], set()
    for k, v in sorted([(k, v) for k, v in g.items() if v[0] >= 150], key=excess, reverse=True):
        if k[0] not in seen:
            picks.append((k, v))
            seen.add(k[0])
        if len(picks) == 2:
            break
    parts, rates = [], []
    for k, v in picks:
        year = int(k[1][:4]) + 1 if k[1][-1] == "4" else int(k[1][:4])
        rates.append(100 * v[1] / v[0])
        parts.append(f"{br[k[0]]['branch_name']} ({qn(k[1])} {year})")
    out.append(dict(title="Two unusually weak batches", fig=f"{max(rates):.1f}%", figlabel="Written off, worst batch",
        text=f"Loans given in {' and '.join(parts)} were written off far more often than is normal for those branches.", view="vintage"))

    post = [m for m in months if m >= RAMP_END]
    dips = [m for m in post if S[m]["ce"] < 95] or [min(post, key=lambda m: S[m]["ce"])]
    low = dips[-1]
    st = defaultdict(lambda: [0.0, 0.0])
    for r in P["byBranch"]:
        if r["m"] == low:
            s_ = br[r["b"]]["state"]
            st[s_][0] += r["due"]
            st[s_][1] += r["paid"]
    worst = min(st, key=lambda s_: st[s_][1] / st[s_][0])
    names = {MONTHS[int(m[5:]) - 1] for m in dips}
    month_name = next(iter(names))
    title = f"Collections dip every {month_name}" if len(names) == 1 and len(dips) > 1 else "Collections dip"
    out.append(dict(title=title, fig=pt(S[low]["ce"]), figlabel=mname(low),
        text=f"Only this much of the money due was collected in {mname(low)}. {worst} was hit hardest.", view="collections"))

    d0, d1 = S[RAMP_END], S[last]
    out.append(dict(title="More people pay digitally", fig=f"{d1['dsv']:.1f}%", figlabel=f"By value, {mname(last)}",
        text=f"Up from {d0['dsv']:.1f}% in {mname(RAMP_END)}.", view="digital"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/warehouse.duckdb")
    ap.add_argument("--docs", default="docs")
    ap.add_argument("--template", default="src/dashboard_template.html")
    ap.add_argument("--out", default="docs/index.html")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    con = duckdb.connect(a.db, read_only=True)
    P = build_payload(con, Path(a.docs))
    P["findings"] = findings(P)
    html = Path(a.template).read_text(encoding="utf-8").replace("/*__DATA__*/null", json.dumps(P, separators=(",", ":")))
    Path(a.out).write_text(html, encoding="utf-8")
    print(f"wrote {a.out} ({len(html) / 1024:,.0f} KB)")
    for f in P["findings"]:
        print("-", f["title"])
        print("  ", f["text"])


if __name__ == "__main__":
    main()
