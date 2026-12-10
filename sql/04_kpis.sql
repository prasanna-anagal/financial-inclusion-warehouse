-- KPI tables. Definitions are in docs/kpi_definitions.md.
-- Tables hold additive components (amounts and counts) so any roll-up, for example by
-- state or for the whole portfolio, can divide the summed components.

-- Portfolio health and collection efficiency inputs.
-- Grain: one row per branch, product and month-end.
-- Only loans with status ACTIVE count towards outstanding principal and PAR. Written-off loans
-- are shown separately. A branch-month with no snapshot rows has no row here: it is a data gap.
CREATE OR REPLACE TABLE dw.kpi_portfolio_monthly AS
SELECT
    d.month_label,
    d.month_end,
    f.branch_key,
    f.product_key,
    sum(CASE WHEN f.status = 'ACTIVE' THEN f.outstanding_principal_inr ELSE 0 END)                           AS outstanding_inr,
    sum(CASE WHEN f.status = 'ACTIVE' AND f.days_past_due > 30 THEN f.outstanding_principal_inr ELSE 0 END)  AS par30_inr,
    sum(CASE WHEN f.status = 'ACTIVE' AND f.days_past_due > 90 THEN f.outstanding_principal_inr ELSE 0 END)  AS par90_inr,
    sum(f.amount_due_inr)                                                                                    AS due_inr,
    sum(f.amount_paid_inr)                                                                                   AS paid_inr,
    count(*) FILTER (WHERE f.status = 'ACTIVE')                                                              AS active_loans,
    count(*) FILTER (WHERE f.status = 'WRITTEN_OFF')                                                         AS written_off_loans,
    sum(CASE WHEN f.status = 'WRITTEN_OFF' THEN f.outstanding_principal_inr ELSE 0 END)                      AS written_off_inr
FROM dw.fact_loan_month f
JOIN dw.dim_date d ON d.date_key = f.month_end_key
GROUP BY d.month_label, d.month_end, f.branch_key, f.product_key;

-- The same measures for the whole portfolio, with the share of branches that reported.
CREATE OR REPLACE TABLE dw.kpi_portfolio_summary AS
SELECT
    month_label,
    month_end,
    sum(outstanding_inr)                                           AS outstanding_inr,
    round(100.0 * sum(par30_inr) / sum(outstanding_inr), 2)        AS par30_pct,
    round(100.0 * sum(par90_inr) / sum(outstanding_inr), 2)        AS par90_pct,
    round(100.0 * sum(paid_inr) / sum(due_inr), 2)                 AS collection_efficiency_pct,
    sum(active_loans)                                              AS active_loans,
    sum(written_off_loans)                                         AS written_off_loans,
    count(DISTINCT branch_key)                                     AS branches_reporting
FROM dw.kpi_portfolio_monthly
GROUP BY month_label, month_end;

-- Vintage curves. Grain: disbursement month, product and months on book.
-- For each loan, the repaid share at a given age is (principal - outstanding principal) at the
-- latest snapshot at or before that age. A closed loan counts as fully repaid. A written-off loan
-- keeps the value it had when it was written off. Only ages that have been observed are included.
CREATE OR REPLACE TABLE dw.kpi_vintage AS
WITH snapshot_rows AS (
    SELECT
        f.loan_id,
        date_diff('month', date_trunc('month', l.disbursement_date),
                  strptime(CAST(f.month_end_key AS VARCHAR), '%Y%m%d')::DATE) AS age,
        l.principal_inr - f.outstanding_principal_inr                           AS repaid_inr
    FROM dw.fact_loan_month f
    JOIN dw.dim_loan l USING (loan_id)
),
ages AS (
    SELECT
        l.loan_id, l.cohort_month, l.product_key, l.principal_inr,
        unnest(generate_series(0, 35 - date_diff('month', DATE '2023-04-01', date_trunc('month', l.disbursement_date)))) AS age
    FROM dw.dim_loan l
)
SELECT
    a.cohort_month,
    a.product_key,
    a.age                                  AS months_on_book,
    count(*)                               AS loans,
    sum(a.principal_inr)                   AS disbursed_inr,
    sum(coalesce(s.repaid_inr, 0))         AS repaid_inr,
    round(100.0 * sum(coalesce(s.repaid_inr, 0)) / sum(a.principal_inr), 2) AS repaid_pct
FROM ages a
ASOF LEFT JOIN snapshot_rows s ON a.loan_id = s.loan_id AND a.age >= s.age
GROUP BY a.cohort_month, a.product_key, a.age;

-- Collections by month, channel, branch and product, from accepted payments.
-- Grain: one row per month, channel, branch and product.
CREATE OR REPLACE TABLE dw.kpi_collections_monthly AS
SELECT
    d.month_label,
    c.channel_code,
    c.is_digital,
    t.branch_key,
    t.product_key,
    count(*)           AS payments,
    sum(t.amount_inr)  AS value_inr
FROM dw.fact_repayment_txn t
JOIN dw.dim_date d    ON d.date_key = t.date_key
JOIN dw.dim_channel c ON c.channel_key = t.channel_key
GROUP BY d.month_label, c.channel_code, c.is_digital, t.branch_key, t.product_key;

-- Digital share of collections for the whole portfolio, with growth.
-- Growth rates are growth of digital collections: month on month and against the same month a year earlier.
-- The book starts from zero in April 2023, so April to September 2023 is a ramp-up period. Growth is only
-- calculated against comparison months from October 2023 onward.
CREATE OR REPLACE TABLE dw.kpi_digital_monthly AS
WITH m AS (
    SELECT
        month_label,
        sum(value_inr)                                           AS total_value_inr,
        sum(value_inr) FILTER (WHERE is_digital)                 AS digital_value_inr,
        sum(payments)                                            AS total_payments,
        sum(payments) FILTER (WHERE is_digital)                  AS digital_payments,
        count(DISTINCT branch_key)                               AS branches_reporting
    FROM dw.kpi_collections_monthly
    GROUP BY month_label
),
s AS (
    SELECT
        *,
        round(100.0 * digital_value_inr / total_value_inr, 2)    AS digital_share_value_pct,
        round(100.0 * digital_payments / total_payments, 2)      AS digital_share_count_pct
    FROM m
)
SELECT
    *,
    month_label < '2023-10' AS is_ramp_up,
    CASE WHEN lag(month_label, 1) OVER (ORDER BY month_label) >= '2023-10'
         THEN round(100.0 * (digital_value_inr / lag(digital_value_inr, 1) OVER (ORDER BY month_label) - 1), 2) END AS digital_value_mom_pct,
    CASE WHEN lag(month_label, 12) OVER (ORDER BY month_label) >= '2023-10'
         THEN round(100.0 * (digital_value_inr / lag(digital_value_inr, 12) OVER (ORDER BY month_label) - 1), 2) END AS digital_value_yoy_pct,
    CASE WHEN lag(month_label, 1) OVER (ORDER BY month_label) >= '2023-10'
         THEN round(digital_share_value_pct - lag(digital_share_value_pct, 1) OVER (ORDER BY month_label), 2) END AS digital_share_mom_points,
    CASE WHEN lag(month_label, 12) OVER (ORDER BY month_label) >= '2023-10'
         THEN round(digital_share_value_pct - lag(digital_share_value_pct, 12) OVER (ORDER BY month_label), 2) END AS digital_share_yoy_points
FROM s;

-- Average payment size by channel and month, in rupees.
CREATE OR REPLACE TABLE dw.kpi_payment_size_monthly AS
SELECT month_label, channel_code, sum(payments) AS payments, sum(value_inr) AS value_inr,
       round(sum(value_inr) / sum(payments), 2) AS average_payment_inr
FROM dw.kpi_collections_monthly
GROUP BY month_label, channel_code;

-- Cohort quality. Grain: branch and disbursement month.
-- Counts loans that were written off at any time up to the last snapshot. Recent cohorts have had
-- little time to reach 180 days past due, so reports should compare seasoned cohorts only.
CREATE OR REPLACE TABLE dw.kpi_cohort_quality AS
SELECT
    l.branch_key,
    l.cohort_month,
    count(*)                                   AS loans,
    count(w.loan_id)                           AS written_off_loans,
    sum(l.principal_inr)                       AS disbursed_inr,
    sum(l.principal_inr) FILTER (WHERE w.loan_id IS NOT NULL) AS written_off_disbursed_inr
FROM dw.dim_loan l
LEFT JOIN (SELECT DISTINCT loan_id FROM dw.fact_loan_month WHERE status = 'WRITTEN_OFF') w USING (loan_id)
GROUP BY l.branch_key, l.cohort_month;
