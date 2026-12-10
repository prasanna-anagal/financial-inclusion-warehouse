-- Dimension tables of the star schema.

CREATE SCHEMA IF NOT EXISTS dw;

-- One row per calendar day. The financial year runs from April to March.
CREATE OR REPLACE TABLE dw.dim_date AS
SELECT
    CAST(strftime(d, '%Y%m%d') AS INTEGER)                       AS date_key,
    CAST(d AS DATE)                                              AS date,
    CAST(date_trunc('month', d) AS DATE)                         AS month_start,
    CAST(last_day(d) AS DATE)                                    AS month_end,
    strftime(d, '%Y-%m')                                         AS month_label,
    year(d)                                                      AS calendar_year,
    month(d)                                                     AS calendar_month,
    CASE WHEN month(d) >= 4 THEN year(d) ELSE year(d) - 1 END    AS fin_year_start,
    'FY' || CAST(CASE WHEN month(d) >= 4 THEN year(d) ELSE year(d) - 1 END AS VARCHAR) || '-' ||
        right(CAST(CASE WHEN month(d) >= 4 THEN year(d) + 1 ELSE year(d) END AS VARCHAR), 2) AS fin_year,
    ((month(d) + 8) % 12) // 3 + 1                                       AS fin_quarter,
    d = last_day(d)                                              AS is_month_end
FROM generate_series(DATE '2023-04-01', DATE '2026-03-31', INTERVAL 1 DAY) AS t(d);

CREATE OR REPLACE TABLE dw.dim_branch AS
SELECT row_number() OVER (ORDER BY state, branch_code) AS branch_key, branch_code, branch_name, state
FROM raw.branches;

CREATE OR REPLACE TABLE dw.dim_product AS
SELECT * FROM (VALUES
    (1, 'GL',   'Weekly group loan',   'WEEKLY',  'Flat rate'),
    (2, 'EMI',  'Monthly EMI loan',    'MONTHLY', 'Reducing balance'),
    (3, 'FLAT', 'Flat-rate loan',      'MONTHLY', 'Flat rate')
) AS t(product_key, product_code, product_name, repayment_frequency, interest_basis);

CREATE OR REPLACE TABLE dw.dim_segment AS
SELECT row_number() OVER (ORDER BY borrower_segment) AS segment_key, borrower_segment
FROM (SELECT DISTINCT borrower_segment FROM staging.loans);

CREATE OR REPLACE TABLE dw.dim_channel AS
SELECT * FROM (VALUES
    (1, 'CASH',          'Cash at branch',    FALSE),
    (2, 'UPI',           'UPI',               TRUE),
    (3, 'BANK_TRANSFER', 'Bank transfer',     TRUE)
) AS t(channel_key, channel_code, channel_name, is_digital);

-- One row per loan. The cohort is the month of disbursement, used for vintage curves.
CREATE OR REPLACE TABLE dw.dim_loan AS
SELECT
    l.loan_id,
    l.borrower_id,
    l.disbursement_date,
    strftime(l.disbursement_date, '%Y-%m')    AS cohort_month,
    l.principal_inr,
    l.instalment_count,
    b.branch_key,
    p.product_key,
    s.segment_key
FROM staging.loans l
JOIN dw.dim_branch  b ON b.branch_code = l.branch_code
JOIN dw.dim_product p ON p.product_code = l.product_code
JOIN dw.dim_segment s ON s.borrower_segment = l.borrower_segment;
