# Profile of the raw data

This report is produced by `src/profile_raw.py`. It looks only at the raw tables.

## Table overview

| Table | Rows | Columns with empty values |
| --- | ---: | --- |
| branch_cash_ledger | 782,130 | none |
| branches | 16 | none |
| core_loan_months | 574,118 | none |
| gateway_payments | 336,303 | none |
| loan_master | 50,120 | none |

## Duplicates

- Exact duplicate rows in the loan master: 120
- Loan identifiers repeated in the loan master: 120
- Repeated payment references in gateway_payments: 1,350
- Repeated payment references in branch_cash_ledger: 3,105
- Repeated loan and month combinations in the core snapshot: 0

## Spelling and format variations

State values in the loan master: Maharashtra (15,288), Karnataka (12,819), Tamil Nadu (12,152), Odisha (9,769), Tamilnadu (92)
- Loans whose state is not in the branch reference list: 92 (Tamilnadu)
- Loans whose branch code does not match the branch reference list exactly: 61 (case or spacing differences)

## Dates and amounts

Date formats found: the loan master and the gateway export use year-month-day, and the branch cash ledger uses day-month-year.
- Ledger dates that cannot be read as day-month-year: 0
- Gateway dates that cannot be read as year-month-day: 0
- Zero or negative payment amounts: 0
- Disbursement dates run from 2023-04-01 to 2026-03-31.

### Average payment amount by month and source

- Rows in the gateway source from 2025-01 onward, where the average amount changes by a factor of 99: 247,130 (the amounts appear to switch from rupees to paise)

## Relationships between tables

- Payments whose loan number is not in the loan master: 150
- Payments dated before the loan was disbursed: 80
- Single payments larger than a quarter of the loan principal: 15 (an instalment is normally well below this share)
- Payments more than five times the median payment of the same loan: 38 (likely keying errors)
- Payments received after the loan's last snapshot row, on loans already written off: 11,513 (worth 31,002,724 rupees; these are recoveries that the monthly snapshot does not carry)
- Core snapshot rows whose loan is not in the loan master: 0

## Completeness by branch and month

- Branch KA-MYS has 0 snapshot rows in 2025-06, against 1321 before and 1374 after: 1

## Agreement between the core snapshot and the payment files

Core snapshot total paid: 3,544,371,494. Payment files total (units adjusted): 3,590,750,361. Difference: 46,378,867 (1.31%).

After counting each payment reference once, the payment files total 3,576,909,480, a difference of 32,537,986 (0.92%).

Months with the largest difference:

| Month | Core | Payment files | Difference |
| --- | ---: | ---: | ---: |
| 2025-10 | 154,300,142 | 157,411,249 | 3,111,107 |
| 2025-12 | 173,218,406 | 176,055,358 | 2,836,951 |
| 2026-03 | 179,359,019 | 182,180,858 | 2,821,838 |
| 2026-01 | 171,151,398 | 173,954,068 | 2,802,670 |
| 2026-02 | 157,948,588 | 160,630,672 | 2,682,084 |

