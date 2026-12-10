# Data quality test results (rounds 1 to 2)

A test passes when it returns no failing rows. The raw column shows how many rows break the rule in the source data. The final column shows the same rule on the cleaned tables.

| Test | Round | Rule | Failing rows, raw | Failing rows, final | Final result |
| --- | ---: | --- | ---: | ---: | --- |
| T01 Unique loan identifiers | 1 | A loan identifier appears once in the loan master. | 120 | 0 | Pass |
| T02 Unique payment references | 1 | A payment reference appears once across both payment sources. | 4,455 | 0 | Pass |
| T03 Unique loan and month | 1 | A loan has at most one snapshot row per month-end. | 0 | 0 | Pass |
| T04 Positive payment amounts | 1 | Every payment amount is greater than zero. | 0 | 0 | Pass |
| T05 Valid loan terms | 1 | Principal is positive, the instalment count is positive and the disbursement date is inside the reporting window. | 0 | 0 | Pass |
| T06 Payments belong to a known loan | 1 | Every payment refers to a loan in the loan master. | 150 | 0 | Pass |
| T07 No payment before disbursement | 1 | A payment is dated on or after the disbursement date. | 80 | 0 | Pass |
| T08 Dates can be read | 1 | Every date in the payment and snapshot sources can be read in its stated format. | 0 | 0 | Pass |
| T09 Facts join to the date dimension | 1 | Every fact row has a matching date in dim_date. | not applicable | 0 | Pass |
| T10 Facts join to branch, product and segment | 1 | Every fact row has a matching branch, product and segment. | not applicable | 0 | Pass |
| T11 Payments join to a channel | 1 | Every accepted payment has a matching channel. | not applicable | 0 | Pass |
| T12 Branch code matches the reference list | 1 | The branch code in the loan master matches the branch reference list exactly. | 61 | 0 | Pass |
| T13 State matches the branch | 1 | The state of a loan is the state of its branch in the reference list. | 92 | 0 | Pass |
| T14 Outstanding principal within bounds | 1 | Outstanding principal is between zero and the amount disbursed. | 0 | 0 | Pass |
| T15 Days past due is sensible | 1 | Days past due is between 0 and 3,650. | 0 | 0 | Pass |
| T16 Nothing after closure or write-off | 1 | A loan has no snapshot rows after the month it was closed or written off. | 0 | 0 | Pass |
| T17 Snapshot starts at disbursement | 1 | No snapshot row is dated before the month of disbursement. | 0 | 0 | Pass |
| T18 Paid within due | 1 | For each loan, cumulative amount paid is at most the cumulative amount due. Loans in a branch with a documented data gap are excluded from the final check. | 701 | 0 | Pass |
| T19 Instalments and amount due agree | 1 | A month with no instalments due has no amount due, and a month with instalments due has an amount due. | 0 | 0 | Pass |
| T20 Payments reconcile to the snapshot | 1 | For each loan and month, payments received equal the amount paid in the snapshot. In the final layer, the number of loan-months that differ may not exceed the number of rejected payments. | 185,844 | 0 | Pass |
| T21 No missing branch-months | 1 | Every branch has snapshot rows in every month between its first and last month. | 1 | 0 | Pass |
| T22 Financial calendar is correct | 1 | The financial year runs April to March and quarters run 1 to 4. | not applicable | 0 | Pass |
| T23 Dimension keys are unique | 1 | Each dimension key identifies exactly one row. | not applicable | 0 | Pass |
| T24 Money has at most two decimals | 1 | Raw amounts carry at most two decimal places. | 0 | not applicable | not applicable |
| T25 Source amounts keep one unit | 2 | The monthly average payment in a source does not change by a factor above 20 from one month to the next. | 1 | 0 | Pass |
| T26 Payment not far above the scheduled instalment | 2 | A payment is at most 1.5 times the scheduled instalment of its loan. | 40 | 0 | Pass |
| T27 Payment not far above the loan's usual payment | 2 | A payment is at most five times the median payment of the same loan (loans with five or more payments). | 38 | 0 | Pass |

Tests defined: 27. Tests run on the final layer: 26, of which 26 pass.

## Planted problems and the tests that flagged them

| ID | Planted problem | Specific test | Failing rows in raw data | Flagged |
| --- | --- | --- | ---: | --- |
| S1 | Duplicate payment rows with the same reference | T02 | T02: 4,455 | Yes |
| S2 | Duplicate rows in the loan master | T01 | T01: 120 | Yes |
| S3 | Mysuru branch (KA-MYS) has no loan snapshot rows and no payments for June 2025 | T21 | T21: 1 | Yes |
| S4 | Digital gateway amounts reported in paise from January 2025 (earlier months in rupees) | T25 | T25: 1 | Yes |
| S5 | Payments dated before the disbursement date of the loan | T07 | T07: 80 | Yes |
| S6 | Payments referring to loan numbers that are not in the loan master | T06 | T06: 150 | Yes |
| S7 | Branch code in lower case with a trailing space in the loan master | T12 | T12: 61 | Yes |
| S8 | State name spelled two ways for Tamil Nadu loans | T13 | T13: 92 | Yes |
| S9 | Payment amounts keyed ten times too large | T26, T27 | T26: 40, T27: 38 | Yes |

Failing row counts can be slightly higher than the planted counts, because a planted row that was later duplicated is counted twice.

