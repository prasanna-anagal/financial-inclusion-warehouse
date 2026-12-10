-- Staging layer: typed, cleaned copies of the raw tables.
-- Money is held in rupees as DECIMAL(18,2), which is exact to two decimal places.

CREATE SCHEMA IF NOT EXISTS staging;

-- The payment gateway changed its export unit. Evidence: the average amount rises by
-- about 100 times from January 2025 (see docs/profiling_report.md).
CREATE OR REPLACE TABLE staging.source_unit_rules AS
SELECT * FROM (VALUES
    ('LEDGER',  DATE '2000-01-01', 'RUPEES'),
    ('GATEWAY', DATE '2000-01-01', 'RUPEES'),
    ('GATEWAY', DATE '2025-01-01', 'PAISE')
) AS t(source_system, effective_from, unit);

-- Loans: one row per loan. State comes from the branch reference list, so spelling
-- variants in the loan master do not matter. Branch codes are trimmed and upper-cased.
CREATE OR REPLACE TABLE staging.loans AS
WITH cleaned AS (
    SELECT
        l.loan_id,
        l.borrower_id,
        b.state,
        b.branch_code,
        l.product_code,
        l.borrower_segment,
        CAST(l.disbursement_date AS DATE)                         AS disbursement_date,
        CAST(l.principal_inr AS DECIMAL(18,2))                       AS principal_inr,
        CAST(l.instalment_count AS INTEGER)                       AS instalment_count,
        l.frequency,
        CAST(l.annual_rate_pct AS DOUBLE)                         AS annual_rate_pct
    FROM raw.loan_master l
    JOIN raw.branches b ON upper(trim(l.branch_code)) = b.branch_code
),
one_per_loan AS (
    SELECT * FROM cleaned QUALIFY row_number() OVER (PARTITION BY loan_id ORDER BY disbursement_date) = 1
)
SELECT
    *,
    -- Approximate scheduled instalment, used to spot payments that are far too large.
    CAST(round(CASE
        WHEN product_code = 'EMI'  THEN principal_inr * (annual_rate_pct / 1200) / (1 - power(1 + annual_rate_pct / 1200, -instalment_count))
        WHEN product_code = 'GL'   THEN principal_inr * (1 + annual_rate_pct / 100 * instalment_count / 52.0) / instalment_count
        ELSE                            principal_inr * (1 + annual_rate_pct / 100 * instalment_count / 12.0) / instalment_count
    END, 2) AS DECIMAL(18,2)) AS scheduled_instalment_inr
FROM one_per_loan;

-- Monthly snapshot from the core system.
CREATE OR REPLACE TABLE staging.core_months AS
SELECT
    loan_id,
    CAST(month_end AS DATE)                                   AS month_end,
    CAST(instalments_due AS INTEGER)                          AS instalments_due,
    CAST(amount_due_inr AS DECIMAL(18,2))                     AS amount_due_inr,
    CAST(amount_paid_inr AS DECIMAL(18,2))                    AS amount_paid_inr,
    CAST(days_past_due AS INTEGER)                            AS days_past_due,
    CAST(outstanding_principal_inr AS DECIMAL(18,2))          AS outstanding_principal_inr,
    status
FROM raw.core_loan_months;

-- All payments from both sources, in one shape. Each reference is kept once.
CREATE OR REPLACE TABLE staging.payments_all AS
WITH unioned AS (
    SELECT 'LEDGER' AS source_system, receipt_no AS payment_ref, loan_id,
           try_strptime(receipt_date, '%d-%m-%Y')::DATE AS paid_on,
           'CASH' AS channel,
           CAST(try_cast(amount_inr AS DOUBLE) AS DECIMAL(18,2)) AS amount_inr
    FROM raw.branch_cash_ledger
    UNION ALL
    SELECT 'GATEWAY', gateway_ref, loan_id,
           try_cast(paid_on AS DATE),
           mode,
           CASE WHEN try_cast(paid_on AS DATE) >= (SELECT effective_from FROM staging.source_unit_rules WHERE source_system = 'GATEWAY' AND unit = 'PAISE')
                THEN CAST(round(try_cast(amount AS DOUBLE) / 100, 2) AS DECIMAL(18,2))
                ELSE CAST(try_cast(amount AS DOUBLE) AS DECIMAL(18,2)) END
    FROM raw.gateway_payments
)
SELECT * FROM unioned QUALIFY row_number() OVER (PARTITION BY payment_ref ORDER BY paid_on) = 1;

-- Payments that fail a rule are set aside with the first reason that applies.
CREATE OR REPLACE TABLE staging.payments_checked AS
SELECT
    p.*,
    CASE
        WHEN p.paid_on IS NULL OR p.amount_inr IS NULL OR p.amount_inr <= 0 THEN 'INVALID_DATE_OR_AMOUNT'
        WHEN l.loan_id IS NULL                                                  THEN 'UNKNOWN_LOAN'
        WHEN p.paid_on < l.disbursement_date                                    THEN 'DATE_BEFORE_DISBURSEMENT'
        WHEN p.amount_inr > 1.5 * l.scheduled_instalment_inr                THEN 'AMOUNT_ABOVE_SCHEDULE'
        ELSE NULL
    END AS reject_reason
FROM staging.payments_all p
LEFT JOIN staging.loans l USING (loan_id);

CREATE OR REPLACE TABLE staging.payments AS
SELECT source_system, payment_ref, loan_id, paid_on, channel, amount_inr
FROM staging.payments_checked WHERE reject_reason IS NULL;

CREATE OR REPLACE TABLE staging.rejected_payments AS
SELECT source_system, payment_ref, loan_id, paid_on, channel, amount_inr, reject_reason
FROM staging.payments_checked WHERE reject_reason IS NOT NULL;

-- A short record of what each cleaning step changed.
CREATE OR REPLACE TABLE staging.cleaning_log AS
SELECT * FROM (VALUES
    ('Loan master rows read',                         (SELECT count(*) FROM raw.loan_master)),
    ('Loans kept after removing duplicates',          (SELECT count(*) FROM staging.loans)),
    ('Payment rows read (both sources)',              (SELECT (SELECT count(*) FROM raw.branch_cash_ledger) + (SELECT count(*) FROM raw.gateway_payments))),
    ('Payments kept after removing repeated references', (SELECT count(*) FROM staging.payments_all)),
    ('Payments rejected',                             (SELECT count(*) FROM staging.rejected_payments)),
    ('Payments accepted',                             (SELECT count(*) FROM staging.payments))
) AS t(step, row_count);
