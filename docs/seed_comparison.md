# Planted problems compared with profiling findings

The profile was produced without access to the planted list. This table compares the two afterwards.

| ID | Planted problem | Rows planted | Rows flagged by the profile | Result |
| --- | --- | ---: | ---: | --- |
| S1 | Duplicate payment rows with the same reference | 4,455 | 4,455 | Found |
| S2 | Duplicate rows in the loan master | 120 | 120 | Found |
| S3 | Mysuru branch (KA-MYS) has no loan snapshot rows and no payments for June 2025 | 2,470 | 1 branch-month | Found |
| S4 | Digital gateway amounts reported in paise from January 2025 (earlier months in rupees) | 247,130 | 247,130 | Found |
| S5 | Payments dated before the disbursement date of the loan | 80 | 80 | Found |
| S6 | Payments referring to loan numbers that are not in the loan master | 150 | 150 | Found |
| S7 | Branch code in lower case with a trailing space in the loan master | 60 | 61 | Found |
| S8 | State name spelled two ways for Tamil Nadu loans | 90 | 92 | Found |
| S9 | Payment amounts keyed ten times too large | 40 | 38 | Found, with a small shortfall (38 of 40) |

Flagged counts can exceed planted counts slightly, because a planted row that was later duplicated is counted twice.

## Findings that were not planted

- Single payments larger than a quarter of the loan principal: 15 (an instalment is normally well below this share).
- Payments received after the loan's last snapshot row, on loans already written off: 11,513 (worth 31,002,724 rupees; these are recoveries that the monthly snapshot does not carry).

