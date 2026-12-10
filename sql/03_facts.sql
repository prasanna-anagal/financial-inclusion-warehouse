-- Fact tables of the star schema.

-- Grain: one row per loan per month-end, from the month of disbursement until the loan
-- is closed or written off (that final month included).
CREATE OR REPLACE TABLE dw.fact_loan_month AS
SELECT
    CAST(strftime(m.month_end, '%Y%m%d') AS INTEGER) AS month_end_key,
    m.loan_id,
    d.branch_key,
    d.product_key,
    d.segment_key,
    m.instalments_due,
    m.amount_due_inr,
    m.amount_paid_inr,
    m.days_past_due,
    m.outstanding_principal_inr,
    m.status
FROM staging.core_months m
JOIN dw.dim_loan d USING (loan_id);

-- Grain: one row per accepted payment. Payments received after a loan was written off
-- stay here, because they are real cash, but the monthly snapshot does not carry them.
CREATE OR REPLACE TABLE dw.fact_repayment_txn AS
SELECT
    p.payment_ref,
    CAST(strftime(p.paid_on, '%Y%m%d') AS INTEGER) AS date_key,
    p.loan_id,
    d.branch_key,
    d.product_key,
    d.segment_key,
    c.channel_key,
    p.source_system,
    p.amount_inr
FROM staging.payments p
JOIN dw.dim_loan d USING (loan_id)
JOIN dw.dim_channel c ON c.channel_code = p.channel;

-- Branch and month combinations where the snapshot has no rows although the months on
-- both sides do. These are recorded as data gaps and are never counted as zero.
CREATE OR REPLACE TABLE dw.data_gaps AS
WITH counts AS (
    SELECT f.branch_key, dd.month_label, count(*) AS n
    FROM dw.fact_loan_month f JOIN dw.dim_date dd ON dd.date_key = f.month_end_key
    GROUP BY 1, 2
),
grid AS (
    SELECT b.branch_key, m.month_label
    FROM dw.dim_branch b
    CROSS JOIN (SELECT DISTINCT month_label FROM dw.dim_date) m
),
joined AS (
    SELECT g.branch_key, g.month_label, coalesce(c.n, 0) AS n
    FROM grid g LEFT JOIN counts c USING (branch_key, month_label)
),
neighbours AS (
    SELECT *, lag(n) OVER (PARTITION BY branch_key ORDER BY month_label) AS previous_n,
              lead(n) OVER (PARTITION BY branch_key ORDER BY month_label) AS next_n
    FROM joined
)
SELECT branch_key, month_label, n AS snapshot_rows, previous_n, next_n
FROM neighbours
WHERE n < 0.2 * least(previous_n, next_n);
