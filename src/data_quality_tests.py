"""Data quality tests.

Every test is a query that returns the rows which break a rule, so an empty result is a pass.
A test can have a raw version (run on the source tables, to see what it detects) and a final
version (run on the cleaned staging and warehouse tables, to show the cleaning worked).

Raw tables are text. The views created in RAW_VIEWS give them types without changing any value.
"""

RAW_VIEWS = """
CREATE OR REPLACE TEMP VIEW rl AS
SELECT loan_id, upper(branch_code) AS branch_raw, branch_code, state, product_code,
       try_cast(disbursement_date AS DATE) AS disbursed, try_cast(principal_inr AS DOUBLE) AS principal,
       try_cast(instalment_count AS INTEGER) AS n_inst, try_cast(annual_rate_pct AS DOUBLE) AS rate
FROM raw.loan_master;

CREATE OR REPLACE TEMP VIEW rp AS
SELECT 'LEDGER' AS src, receipt_no AS ref, loan_id, try_strptime(receipt_date, '%d-%m-%Y')::DATE AS paid_on,
       try_cast(amount_inr AS DOUBLE) AS amount, receipt_date AS raw_date
FROM raw.branch_cash_ledger
UNION ALL
SELECT 'GATEWAY', gateway_ref, loan_id, try_cast(paid_on AS DATE), try_cast(amount AS DOUBLE), paid_on
FROM raw.gateway_payments;

-- Payments with the gateway unit change corrected (amounts in rupees). Used by the size tests,
-- so they test keying errors only. T25 covers the unit change.
CREATE OR REPLACE TEMP VIEW rp_inr AS
SELECT src, ref, loan_id, paid_on,
       CASE WHEN src = 'GATEWAY' AND paid_on >= DATE '2025-01-01' THEN amount / 100.0 ELSE amount END AS amount
FROM rp;

CREATE OR REPLACE TEMP VIEW rc AS
SELECT loan_id, try_cast(month_end AS DATE) AS month_end, try_cast(instalments_due AS INTEGER) AS due_n,
       try_cast(amount_due_inr AS DOUBLE) AS due, try_cast(amount_paid_inr AS DOUBLE) AS paid,
       try_cast(days_past_due AS INTEGER) AS dpd, try_cast(outstanding_principal_inr AS DOUBLE) AS outstanding, status
FROM raw.core_loan_months;
"""

# Rows of the form (id, round, name, rule, raw_sql, final_sql).
TESTS = [
    ("T01", 1, "Unique loan identifiers", "A loan identifier appears once in the loan master.",
     "SELECT loan_id FROM rl GROUP BY 1 HAVING count(*) > 1",
     "SELECT loan_id FROM staging.loans GROUP BY 1 HAVING count(*) > 1"),
    ("T02", 1, "Unique payment references", "A payment reference appears once across both payment sources.",
     "SELECT ref FROM rp GROUP BY 1 HAVING count(*) > 1",
     "SELECT payment_ref FROM dw.fact_repayment_txn GROUP BY 1 HAVING count(*) > 1"),
    ("T03", 1, "Unique loan and month", "A loan has at most one snapshot row per month-end.",
     "SELECT loan_id, month_end FROM rc GROUP BY 1, 2 HAVING count(*) > 1",
     "SELECT loan_id, month_end_key FROM dw.fact_loan_month GROUP BY 1, 2 HAVING count(*) > 1"),
    ("T04", 1, "Positive payment amounts", "Every payment amount is greater than zero.",
     "SELECT ref FROM rp WHERE amount IS NULL OR amount <= 0",
     "SELECT payment_ref FROM dw.fact_repayment_txn WHERE amount_inr IS NULL OR amount_inr <= 0"),
    ("T05", 1, "Valid loan terms", "Principal is positive, the instalment count is positive and the disbursement date is inside the reporting window.",
     "SELECT loan_id FROM rl WHERE principal <= 0 OR n_inst <= 0 OR disbursed NOT BETWEEN DATE '2023-04-01' AND DATE '2026-03-31'",
     "SELECT loan_id FROM dw.dim_loan WHERE principal_inr <= 0 OR instalment_count <= 0 OR disbursement_date NOT BETWEEN DATE '2023-04-01' AND DATE '2026-03-31'"),
    ("T06", 1, "Payments belong to a known loan", "Every payment refers to a loan in the loan master.",
     "SELECT ref FROM rp WHERE loan_id NOT IN (SELECT loan_id FROM rl)",
     "SELECT payment_ref FROM dw.fact_repayment_txn f LEFT JOIN dw.dim_loan l USING (loan_id) WHERE l.loan_id IS NULL"),
    ("T07", 1, "No payment before disbursement", "A payment is dated on or after the disbursement date.",
     "SELECT p.ref FROM rp p JOIN (SELECT DISTINCT loan_id, disbursed FROM rl) l USING (loan_id) WHERE p.paid_on < l.disbursed",
     "SELECT f.payment_ref FROM dw.fact_repayment_txn f JOIN dw.dim_loan l USING (loan_id) WHERE f.date_key < CAST(strftime(l.disbursement_date, '%Y%m%d') AS INTEGER)"),
    ("T08", 1, "Dates can be read", "Every date in the payment and snapshot sources can be read in its stated format.",
     "SELECT ref FROM rp WHERE paid_on IS NULL UNION ALL SELECT loan_id FROM rc WHERE month_end IS NULL",
     "SELECT payment_ref FROM dw.fact_repayment_txn WHERE date_key NOT IN (SELECT date_key FROM dw.dim_date)"),
    ("T09", 1, "Facts join to the date dimension", "Every fact row has a matching date in dim_date.",
     None,
     "SELECT loan_id FROM dw.fact_loan_month WHERE month_end_key NOT IN (SELECT date_key FROM dw.dim_date)"),
    ("T10", 1, "Facts join to branch, product and segment", "Every fact row has a matching branch, product and segment.",
     None,
     """SELECT loan_id FROM dw.fact_loan_month WHERE branch_key NOT IN (SELECT branch_key FROM dw.dim_branch)
        OR product_key NOT IN (SELECT product_key FROM dw.dim_product) OR segment_key NOT IN (SELECT segment_key FROM dw.dim_segment)
        UNION ALL
        SELECT loan_id FROM dw.fact_repayment_txn WHERE branch_key NOT IN (SELECT branch_key FROM dw.dim_branch)
        OR product_key NOT IN (SELECT product_key FROM dw.dim_product) OR segment_key NOT IN (SELECT segment_key FROM dw.dim_segment)"""),
    ("T11", 1, "Payments join to a channel", "Every accepted payment has a matching channel.",
     None,
     "SELECT payment_ref FROM dw.fact_repayment_txn WHERE channel_key NOT IN (SELECT channel_key FROM dw.dim_channel)"),
    ("T12", 1, "Branch code matches the reference list", "The branch code in the loan master matches the branch reference list exactly.",
     "SELECT loan_id FROM rl WHERE branch_code NOT IN (SELECT branch_code FROM raw.branches)",
     "SELECT loan_id FROM staging.loans WHERE branch_code NOT IN (SELECT branch_code FROM dw.dim_branch)"),
    ("T13", 1, "State matches the branch", "The state of a loan is the state of its branch in the reference list.",
     "SELECT l.loan_id FROM rl l JOIN raw.branches b ON upper(trim(l.branch_code)) = b.branch_code WHERE l.state <> b.state",
     "SELECT l.loan_id FROM staging.loans l JOIN dw.dim_branch b USING (branch_code) WHERE l.state <> b.state"),
    ("T14", 1, "Outstanding principal within bounds", "Outstanding principal is between zero and the amount disbursed.",
     "SELECT c.loan_id FROM rc c JOIN (SELECT DISTINCT loan_id, principal FROM rl) l USING (loan_id) WHERE c.outstanding < 0 OR c.outstanding > l.principal",
     "SELECT f.loan_id FROM dw.fact_loan_month f JOIN dw.dim_loan l USING (loan_id) WHERE f.outstanding_principal_inr < 0 OR f.outstanding_principal_inr > l.principal_inr"),
    ("T15", 1, "Days past due is sensible", "Days past due is between 0 and 3,650.",
     "SELECT loan_id FROM rc WHERE dpd < 0 OR dpd > 3650",
     "SELECT loan_id FROM dw.fact_loan_month WHERE days_past_due < 0 OR days_past_due > 3650"),
    ("T16", 1, "Nothing after closure or write-off", "A loan has no snapshot rows after the month it was closed or written off.",
     """SELECT c.loan_id FROM rc c JOIN (SELECT loan_id, min(month_end) AS stop FROM rc WHERE status IN ('CLOSED', 'WRITTEN_OFF') GROUP BY 1) s USING (loan_id)
        WHERE c.month_end > s.stop""",
     """SELECT f.loan_id FROM dw.fact_loan_month f JOIN (SELECT loan_id, min(month_end_key) AS stop FROM dw.fact_loan_month WHERE status IN ('CLOSED', 'WRITTEN_OFF') GROUP BY 1) s USING (loan_id)
        WHERE f.month_end_key > s.stop"""),
    ("T17", 1, "Snapshot starts at disbursement", "No snapshot row is dated before the month of disbursement.",
     "SELECT c.loan_id FROM rc c JOIN (SELECT DISTINCT loan_id, disbursed FROM rl) l USING (loan_id) WHERE c.month_end < l.disbursed",
     "SELECT f.loan_id FROM dw.fact_loan_month f JOIN dw.dim_loan l USING (loan_id) WHERE f.month_end_key < CAST(strftime(l.disbursement_date, '%Y%m%d') AS INTEGER)"),
    ("T18", 1, "Paid within due", "For each loan, cumulative amount paid is at most the cumulative amount due. Loans in a branch with a documented data gap are excluded from the final check.",
     """SELECT loan_id, month_end FROM (SELECT loan_id, month_end, sum(paid) OVER w AS cp, sum(due) OVER w AS cd FROM rc
        WINDOW w AS (PARTITION BY loan_id ORDER BY month_end)) WHERE cp > cd + 0.01""",
     """SELECT loan_id, month_end_key FROM (SELECT f.loan_id, f.month_end_key, sum(amount_paid_inr) OVER w AS cp, sum(amount_due_inr) OVER w AS cd, f.branch_key
        FROM dw.fact_loan_month f WINDOW w AS (PARTITION BY f.loan_id ORDER BY f.month_end_key))
        WHERE cp > cd + 0.01 AND branch_key NOT IN (SELECT branch_key FROM dw.data_gaps)"""),
    ("T19", 1, "Instalments and amount due agree", "A month with no instalments due has no amount due, and a month with instalments due has an amount due.",
     "SELECT loan_id FROM rc WHERE (due_n = 0 AND due <> 0) OR (due_n > 0 AND due <= 0)",
     "SELECT loan_id FROM dw.fact_loan_month WHERE (instalments_due = 0 AND amount_due_inr <> 0) OR (instalments_due > 0 AND amount_due_inr <= 0)"),
    ("T20", 1, "Payments reconcile to the snapshot",
     "For each loan and month, payments received equal the amount paid in the snapshot. In the final layer, the number of loan-months that differ may not exceed the number of rejected payments.",
     """WITH p AS (SELECT loan_id, date_trunc('month', paid_on) AS m, sum(amount) AS a FROM rp GROUP BY 1, 2),
             c AS (SELECT loan_id, date_trunc('month', month_end) AS m, sum(paid) AS a FROM rc GROUP BY 1, 2)
        SELECT c.loan_id FROM c LEFT JOIN p USING (loan_id, m) WHERE abs(coalesce(p.a, 0) - c.a) > 0.01""",
     """WITH p AS (SELECT loan_id, date_trunc('month', strptime(CAST(date_key AS VARCHAR), '%Y%m%d')) AS m, sum(amount_inr) AS a FROM dw.fact_repayment_txn GROUP BY 1, 2),
             c AS (SELECT loan_id, date_trunc('month', strptime(CAST(month_end_key AS VARCHAR), '%Y%m%d')) AS m, sum(amount_paid_inr) AS a FROM dw.fact_loan_month GROUP BY 1, 2),
             d AS (SELECT count(*) AS n FROM c LEFT JOIN p USING (loan_id, m) WHERE abs(coalesce(p.a, 0) - c.a) > 0.01)
        SELECT d.n FROM d WHERE d.n > (SELECT count(*) FROM staging.rejected_payments)"""),
    ("T21", 1, "No missing branch-months", "Every branch has snapshot rows in every month between its first and last month.",
     """WITH l AS (SELECT DISTINCT loan_id, upper(trim(branch_code)) AS branch FROM rl),
             c AS (SELECT l.branch, date_trunc('month', rc.month_end) AS m, count(*) AS n FROM rc JOIN l USING (loan_id) GROUP BY 1, 2),
             g AS (SELECT b.branch, t.m FROM (SELECT DISTINCT branch FROM l) b, (SELECT DISTINCT m FROM c) t)
        SELECT g.branch, g.m FROM g LEFT JOIN c USING (branch, m) WHERE c.n IS NULL""",
     """WITH c AS (SELECT f.branch_key, dd.month_label FROM dw.fact_loan_month f JOIN dw.dim_date dd ON dd.date_key = f.month_end_key GROUP BY 1, 2),
             g AS (SELECT b.branch_key, m.month_label FROM dw.dim_branch b CROSS JOIN (SELECT DISTINCT month_label FROM dw.dim_date) m)
        SELECT g.branch_key, g.month_label FROM g LEFT JOIN c USING (branch_key, month_label)
        WHERE c.month_label IS NULL AND (g.branch_key, g.month_label) NOT IN (SELECT branch_key, month_label FROM dw.data_gaps)"""),
    ("T22", 1, "Financial calendar is correct", "The financial year runs April to March and quarters run 1 to 4.",
     None,
     """SELECT date_key FROM dw.dim_date WHERE fin_quarter NOT BETWEEN 1 AND 4
        OR (calendar_month = 4 AND fin_quarter <> 1) OR (calendar_month = 3 AND fin_quarter <> 4)
        OR (calendar_month >= 4 AND fin_year_start <> calendar_year) OR (calendar_month < 4 AND fin_year_start <> calendar_year - 1)"""),
    ("T23", 1, "Dimension keys are unique", "Each dimension key identifies exactly one row.",
     None,
     """SELECT 'branch' FROM dw.dim_branch GROUP BY branch_key HAVING count(*) > 1
        UNION ALL SELECT 'product' FROM dw.dim_product GROUP BY product_key HAVING count(*) > 1
        UNION ALL SELECT 'segment' FROM dw.dim_segment GROUP BY segment_key HAVING count(*) > 1
        UNION ALL SELECT 'channel' FROM dw.dim_channel GROUP BY channel_key HAVING count(*) > 1
        UNION ALL SELECT 'date' FROM dw.dim_date GROUP BY date_key HAVING count(*) > 1
        UNION ALL SELECT 'loan' FROM dw.dim_loan GROUP BY loan_id HAVING count(*) > 1"""),
    ("T24", 1, "Money has at most two decimals", "Raw amounts carry at most two decimal places.",
     "SELECT ref FROM rp WHERE amount IS NOT NULL AND abs(amount * 100 - round(amount * 100)) > 0.001",
     None),

    # Round 2: added after round 1 showed that two planted problems had no specific test.
    ("T25", 2, "Source amounts keep one unit", "The monthly average payment in a source does not change by a factor above 20 from one month to the next.",
     """WITH m AS (SELECT src, date_trunc('month', paid_on) AS mth, avg(amount) AS a FROM rp WHERE paid_on >= DATE '2023-04-01' GROUP BY 1, 2),
             r AS (SELECT src, mth, a / lag(a) OVER (PARTITION BY src ORDER BY mth) AS ratio FROM m)
        SELECT src, mth FROM r WHERE ratio > 20 OR ratio < 0.05""",
     """WITH m AS (SELECT c.channel_code, floor(date_key / 100) AS mth, avg(amount_inr) AS a FROM dw.fact_repayment_txn f
                  JOIN dw.dim_channel c USING (channel_key) GROUP BY 1, 2),
             r AS (SELECT channel_code, mth, a / lag(a) OVER (PARTITION BY channel_code ORDER BY mth) AS ratio FROM m)
        SELECT channel_code, mth FROM r WHERE ratio > 20 OR ratio < 0.05"""),
    ("T26", 2, "Payment not far above the scheduled instalment", "A payment is at most 1.5 times the scheduled instalment of its loan.",
     """SELECT p.ref FROM rp_inr p JOIN (SELECT DISTINCT loan_id, principal, n_inst, rate, product_code FROM rl) l USING (loan_id)
        WHERE p.amount > 1.5 * CASE WHEN l.product_code = 'EMI' THEN l.principal * (l.rate / 1200) / (1 - power(1 + l.rate / 1200, -l.n_inst))
                                    WHEN l.product_code = 'GL' THEN l.principal * (1 + l.rate / 100 * l.n_inst / 52.0) / l.n_inst
                                    ELSE l.principal * (1 + l.rate / 100 * l.n_inst / 12.0) / l.n_inst END""",
     """SELECT f.payment_ref FROM dw.fact_repayment_txn f JOIN staging.loans l USING (loan_id)
        WHERE f.amount_inr > 1.5 * l.scheduled_instalment_inr"""),
    ("T27", 2, "Payment not far above the loan's usual payment", "A payment is at most five times the median payment of the same loan (loans with five or more payments).",
     """WITH m AS (SELECT loan_id, median(amount) AS med, count(*) AS n FROM rp_inr GROUP BY 1)
        SELECT p.ref FROM rp_inr p JOIN m USING (loan_id) WHERE m.n >= 5 AND p.amount > 5 * m.med""",
     """WITH m AS (SELECT loan_id, median(amount_inr) AS med, count(*) AS n FROM dw.fact_repayment_txn GROUP BY 1)
        SELECT f.payment_ref FROM dw.fact_repayment_txn f JOIN m USING (loan_id) WHERE m.n >= 5 AND f.amount_inr > 5 * m.med"""),
]

# Which tests are designed to detect which planted problem (used only for the coverage table).
SEED_TESTS = {
    "S1": ["T02"], "S2": ["T01"], "S3": ["T21"], "S4": ["T25"], "S5": ["T07"],
    "S6": ["T06"], "S7": ["T12"], "S8": ["T13"], "S9": ["T26", "T27"],
}
