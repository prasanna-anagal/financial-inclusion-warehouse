"""Synthetic microfinance portfolio generator.

Produces the raw source files for the analytics warehouse. All data is invented.
The files mimic separate source systems: a loan master, a monthly core-banking
snapshot, a branch cash ledger and a digital payment gateway export.

Known data problems are injected on purpose and listed in seeded_problems.json.
Nothing downstream reads that manifest except the final comparison step.

Usage:
    python src/generate_data.py --loans 50000 --out data/raw
"""
import argparse
import csv
import json
import time
from pathlib import Path

import numpy as np

SEED = 20261209
N_MONTHS = 36                      # April 2023 to March 2026 (three financial years)
FIRST_MONTH = np.datetime64("2023-04")
EPOCH = np.datetime64("1970-01-01")
WRITE_OFF_DPD = 180                # a loan more than 180 days past due is written off
BIG = 10 ** 9                      # stands in for a loan that is never paid

STATES = {
    "Karnataka": [("KA-BLR", "Bengaluru"), ("KA-MYS", "Mysuru"), ("KA-MNG", "Mangaluru"), ("KA-HUB", "Hubballi")],
    "Tamil Nadu": [("TN-CHE", "Chennai"), ("TN-COI", "Coimbatore"), ("TN-MAD", "Madurai"), ("TN-TRI", "Tiruchirappalli")],
    "Maharashtra": [("MH-MUM", "Mumbai"), ("MH-PUN", "Pune"), ("MH-NAG", "Nagpur"), ("MH-NAS", "Nashik")],
    "Odisha": [("OD-BBS", "Bhubaneswar"), ("OD-CTC", "Cuttack"), ("OD-ROU", "Rourkela"), ("OD-BER", "Berhampur")],
}
# Relative repayment risk by branch. Coimbatore is a strong branch, Rourkela a weak one.
BRANCH_RISK = {"TN-COI": 0.6, "OD-ROU": 1.9, "MH-NAG": 1.4, "KA-HUB": 0.8, "KA-MYS": 0.9, "TN-MAD": 1.0}

PRODUCTS = ["GL", "EMI", "FLAT"]   # weekly group loan, monthly reducing-balance EMI, flat-rate loan
SEGMENTS = {
    "GL": (["Women group member", "Agricultural household"], [0.9, 0.1]),
    "EMI": (["Micro-enterprise", "Salaried or wage earner", "Agricultural household"], [0.6, 0.25, 0.15]),
    "FLAT": (["Micro-enterprise", "Agricultural household", "Women group member"], [0.5, 0.3, 0.2]),
}


def days(x):
    """Convert a numpy datetime64 value or array to integer days since 1970-01-01."""
    return (np.asarray(x).astype("datetime64[D]") - EPOCH).astype(np.int64)


def iso(day_numbers):
    return (EPOCH + np.asarray(day_numbers, dtype="timedelta64[D]")).astype(str)


def dmy(day_numbers):
    s = iso(day_numbers)
    return np.char.add(np.char.add(np.char.add(np.array([x[8:10] for x in s]), "-"), np.char.add(np.array([x[5:7] for x in s]), "-")),
                       np.array([x[:4] for x in s]))


def month_index(day_numbers):
    m = np.asarray(day_numbers, dtype="timedelta64[D]") + EPOCH
    return (m.astype("datetime64[M]") - FIRST_MONTH).astype(np.int64)


MONTH_STARTS = days(FIRST_MONTH + np.arange(N_MONTHS + 1))
MONTH_ENDS = MONTH_STARTS[1:] - 1
AS_OF = int(MONTH_ENDS[-1])


def build_loans(rng, n):
    branches = [(st, code, name) for st, lst in STATES.items() for code, name in lst]
    b_codes = np.array([b[1] for b in branches])
    b_state = np.array([b[0] for b in branches])
    b_weight = rng.uniform(0.6, 1.5, len(branches))
    b_weight /= b_weight.sum()
    b_risk = np.array([BRANCH_RISK.get(c, 1.0) for c in b_codes])

    bi = rng.choice(len(branches), n, p=b_weight)
    product = rng.choice(PRODUCTS, n, p=[0.36, 0.34, 0.30])

    disb_months = np.arange(N_MONTHS)              # April 2023 to March 2026
    w = np.linspace(0.6, 1.5, N_MONTHS)
    dm = rng.choice(disb_months, n, p=w / w.sum())
    first = MONTH_STARTS[dm]
    length = MONTH_STARTS[dm + 1] - first
    disb = first + (rng.random(n) * length).astype(np.int64)

    principal = np.zeros(n, dtype=np.int64)          # rupees
    n_inst = np.zeros(n, dtype=np.int64)
    cycle = np.zeros(n, dtype=np.int64)
    rate = np.zeros(n)
    gl, emi, flat = product == "GL", product == "EMI", product == "FLAT"
    principal[gl] = rng.choice(np.arange(20000, 50001, 5000), gl.sum())
    principal[emi] = rng.choice(np.arange(50000, 300001, 10000), emi.sum())
    principal[flat] = rng.choice(np.arange(25000, 100001, 5000), flat.sum())
    n_inst[gl], cycle[gl], rate[gl] = 50, 7, 0.20
    n_inst[emi] = rng.choice([12, 18, 24, 36], emi.sum(), p=[0.3, 0.3, 0.3, 0.1])
    cycle[emi], rate[emi] = 30, 0.24
    n_inst[flat] = rng.choice([12, 18, 24], flat.sum(), p=[0.4, 0.4, 0.2])
    cycle[flat], rate[flat] = 30, 0.18

    segment = np.empty(n, dtype=object)
    for p in PRODUCTS:
        m = product == p
        names, probs = SEGMENTS[p]
        segment[m] = rng.choice(names, m.sum(), p=probs)

    # Repayment behaviour of each loan: 0 good, 1 slow payer, 2 eventual default.
    risk = b_risk[bi].copy()
    # One weak cohort: Madurai loans disbursed July to September 2024.
    weak = (b_codes[bi] == "TN-MAD") & (dm >= 15) & (dm <= 17)
    risk[weak] *= 2.2
    base_def = np.select([gl, emi, flat], [0.025, 0.05, 0.06])
    base_slow = np.select([gl, emi, flat], [0.12, 0.14, 0.18])
    u = rng.random(n)
    p_def = np.clip(base_def * risk, 0, 0.5)
    p_slow = np.clip(base_slow * risk, 0, 0.6)
    cls = np.where(u < p_def, 2, np.where(u < p_def + p_slow, 1, 0))
    stop_after = np.ceil(n_inst * rng.uniform(0.1, 0.9, n)).astype(np.int64)

    return dict(
        loan_idx=np.arange(n), loan_id=np.array(["LN%07d" % (i + 1) for i in range(n)]),
        borrower_id=np.array(["BR%07d" % (i + 1) for i in range(n)]),
        state=b_state[bi], branch=b_codes[bi], product=product, segment=segment,
        disb=disb, disb_month=dm, principal=principal, n_inst=n_inst, cycle=cycle, rate=rate,
        cls=cls, stop_after=stop_after,
        branches=branches,
    )


def build_schedule(L):
    """Instalment schedule. Amounts are held as integers in hundredths of a rupee, so that
    rounding is exact. The final instalment absorbs any remainder, so the schedule adds up."""
    n = len(L["principal"])
    P = L["principal"] * 100
    k_n = L["n_inst"]
    width = 50
    due2d = np.zeros((n, width), dtype=np.int64)
    prin2d = np.zeros((n, width), dtype=np.int64)
    kk = np.arange(width)[None, :]
    valid = kk < k_n[:, None]
    last_col = k_n - 1
    rows = np.arange(n)

    simple = L["product"] != "EMI"
    if simple.any():
        s = np.where(simple)[0]
        periods = np.where(L["product"][s] == "GL", 52.0, 12.0)
        total = np.rint(P[s] * (1 + L["rate"][s] * k_n[s] / periods)).astype(np.int64)
        inst = np.rint(total / k_n[s]).astype(np.int64)
        prin = P[s] // k_n[s]
        due2d[s] = np.where(valid[s], inst[:, None], 0)
        prin2d[s] = np.where(valid[s], prin[:, None], 0)
        due2d[s, last_col[s]] = total - (k_n[s] - 1) * inst
        prin2d[s, last_col[s]] = P[s] - (k_n[s] - 1) * prin

    e = np.where(L["product"] == "EMI")[0]
    if len(e):
        r = L["rate"][e] / 12
        ne = k_n[e]
        emi_amt = np.rint(P[e] * r / (1 - (1 + r) ** (-ne))).astype(np.int64)
        bal = P[e].copy()
        for k in range(36):
            active = ne > k
            interest = np.rint(bal * r).astype(np.int64)
            is_last = ne == k + 1
            principal_k = np.where(is_last, bal, emi_amt - interest)
            due_k = np.where(is_last, bal + interest, emi_amt)
            due2d[e, k] = np.where(active, due_k, 0)
            prin2d[e, k] = np.where(active, principal_k, 0)
            bal = np.where(active, bal - principal_k, bal)
    return due2d, prin2d


def simulate(rng, L, due2d, prin2d):
    n = len(L["principal"])
    k_n = L["n_inst"]
    T = int(k_n.sum())
    loan_of = np.repeat(np.arange(n), k_n)
    starts = np.cumsum(k_n) - k_n
    k0 = np.arange(T) - np.repeat(starts, k_n)
    due_date = L["disb"][loan_of] + L["cycle"][loan_of] * (k0 + 1)
    keep = due_date <= AS_OF
    loan_of, k0, due_date = loan_of[keep], k0[keep], due_date[keep]
    due = due2d[loan_of, k0]
    prin = prin2d[loan_of, k0]
    m = len(loan_of)

    cls = L["cls"][loan_of]
    u = rng.random(m)
    delay_good = np.where(u < 0.72, 0, rng.integers(1, 6, m))
    delay_slow = np.where(rng.random(m) < 0.20, 0, 1 + rng.gamma(2.0, 8.0, m)).astype(np.int64)
    delay_slow += np.where(rng.random(m) < 0.10, rng.integers(40, 100, m), 0)
    delay = np.where(cls == 1, delay_slow, delay_good).astype(np.int64)
    # Seasonal stress in Odisha during October and November.
    month_of_year = ((due_date.astype("timedelta64[D]") + EPOCH).astype("datetime64[M]").astype(np.int64) % 12) + 1
    stress = (L["state"][loan_of] == "Odisha") & np.isin(month_of_year, [10, 11])
    delay += np.where(stress & (rng.random(m) < 0.5), rng.integers(7, 16, m), 0)

    unpaid = ((cls == 2) & (k0 + 1 > L["stop_after"][loan_of])) | ((cls == 1) & (rng.random(m) < 0.02))
    split = (rng.random(m) < 0.06) & ~unpaid
    pay1 = due_date + delay
    pay2 = pay1 + rng.integers(3, 26, m)
    frac = rng.uniform(0.4, 0.8, m)
    amt1 = np.where(split, np.rint(due * frac).astype(np.int64), due)
    amt2 = due - amt1
    comp = np.where(unpaid, BIG, np.where(split, pay2, pay1))

    e1 = ~unpaid & (pay1 <= AS_OF)
    e2 = split & ~unpaid & (pay2 <= AS_OF)
    pay_loan = np.concatenate([loan_of[e1], loan_of[e2]])
    pay_date = np.concatenate([pay1[e1], pay2[e2]])
    pay_amt = np.concatenate([amt1[e1], amt2[e2]])
    order = np.argsort(pay_date, kind="stable")
    payments = dict(loan=pay_loan[order], date=pay_date[order], amount=pay_amt[order])
    inst = dict(loan=loan_of, due_date=due_date, due=due, prin=prin, comp=comp)
    return inst, payments


def assign_channel(rng, L, pay):
    mi = month_index(pay["date"])
    prod = L["product"][pay["loan"]]
    p_dig = 0.10 + 0.35 * mi / (N_MONTHS - 1)
    p_dig = p_dig + np.select([prod == "EMI", prod == "GL"], [0.15, -0.08], 0.0)
    p_dig = np.clip(p_dig, 0.02, 0.85)
    digital = rng.random(len(mi)) < p_dig
    bank = rng.random(len(mi)) < 0.30
    return np.where(~digital, "CASH", np.where(bank, "BANK_TRANSFER", "UPI"))


def monthly_snapshot(L, inst, pay):
    n = len(L["principal"])
    M = N_MONTHS
    due_m = month_index(inst["due_date"])
    key = inst["loan"] * M + due_m
    due_cnt = np.bincount(key, minlength=n * M).reshape(n, M)
    due_amt = np.bincount(key, weights=inst["due"], minlength=n * M).reshape(n, M).astype(np.int64)
    paid = np.bincount(pay["loan"] * M + month_index(pay["date"]), weights=pay["amount"], minlength=n * M).reshape(n, M).astype(np.int64)

    done = inst["comp"] <= AS_OF
    comp_m = month_index(inst["comp"][done])
    prin_done = np.bincount(inst["loan"][done] * M + comp_m, weights=inst["prin"][done], minlength=n * M).reshape(n, M)
    cum_prin = np.cumsum(prin_done, axis=1)
    outstanding = L["principal"][:, None] * 100 - cum_prin.astype(np.int64)

    dpd = np.zeros((n, M), dtype=np.int64)
    for m in range(M):
        mend = MONTH_ENDS[m]
        mask = (inst["due_date"] <= mend) & (inst["comp"] > mend)
        oldest = np.full(n, BIG, dtype=np.int64)
        np.minimum.at(oldest, inst["loan"][mask], inst["due_date"][mask])
        dpd[:, m] = np.where(oldest < BIG, mend - oldest, 0)

    months = np.arange(M)[None, :]
    started = months >= L["disb_month"][:, None]
    closed_at = np.where(((outstanding <= 0) & started).any(axis=1), np.argmax((outstanding <= 0) & started, axis=1), M)
    written_at = np.where(((dpd > WRITE_OFF_DPD) & started).any(axis=1), np.argmax((dpd > WRITE_OFF_DPD) & started, axis=1), M)
    last = np.minimum(np.minimum(closed_at, written_at), M - 1)
    present = started & (months <= last[:, None])
    status = np.full((n, M), "ACTIVE", dtype=object)
    status[months == closed_at[:, None]] = "CLOSED"
    status[(months == written_at[:, None]) & (written_at[:, None] < closed_at[:, None])] = "WRITTEN_OFF"
    return dict(present=present, due_cnt=due_cnt, due_amt=due_amt, paid=paid, dpd=dpd, outstanding=np.maximum(outstanding, 0), status=status)


def write_csv(path, header, columns):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(zip(*columns))


def rupees(hundredths):
    """Format integer hundredths of a rupee as a rupee amount with two decimals."""
    return np.char.mod("%.2f", np.asarray(hundredths) / 100.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loans", type=int, default=50000)
    ap.add_argument("--out", default="data/raw")
    a = ap.parse_args()
    t0 = time.time()
    rng = np.random.default_rng(SEED)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    L = build_loans(rng, a.loans)
    due2d, prin2d = build_schedule(L)
    inst, pay = simulate(rng, L, due2d, prin2d)
    pay["channel"] = assign_channel(rng, L, pay)
    snap = monthly_snapshot(L, inst, pay)
    print("loans %d, instalments due %d, payments %d (%.0fs)" % (a.loans, len(inst["loan"]), len(pay["loan"]), time.time() - t0))

    manifest = []
    n = a.loans

    # --- Seed: one branch has no data for one month (system outage).
    gap_branch, gap_month = "KA-MYS", 26          # June 2025
    in_gap = L["branch"][pay["loan"]] == gap_branch
    drop_pay = in_gap & (month_index(pay["date"]) == gap_month)
    manifest.append(dict(id="S3", problem="Mysuru branch (KA-MYS) has no loan snapshot rows and no payments for June 2025",
                         rows_affected=int(drop_pay.sum())))
    snap["present"][(L["branch"] == gap_branch), gap_month] = False

    # --- Payments: split into the two source systems.
    keep = ~drop_pay
    loan = pay["loan"][keep]
    date = pay["date"][keep].copy()
    amount = pay["amount"][keep].copy()
    channel = pay["channel"][keep]
    pid = np.array(["LN%07d" % (i + 1) for i in loan], dtype=object)

    # --- Seed: payment dated before the loan was disbursed (year typed wrongly).
    k = rng.choice(len(loan), 80, replace=False)
    date[k] = L["disb"][loan[k]] - rng.integers(30, 400, 80)
    manifest.append(dict(id="S5", problem="Payments dated before the disbursement date of the loan", rows_affected=80))

    # --- Seed: payments pointing at a loan number that does not exist.
    k = rng.choice(len(loan), 150, replace=False)
    pid[k] = np.array(["LN%07d" % (loan[i] + 9000001) for i in k], dtype=object)
    manifest.append(dict(id="S6", problem="Payments referring to loan numbers that are not in the loan master", rows_affected=150))

    # --- Seed: amount with an extra zero.
    k = rng.choice(len(loan), 40, replace=False)
    amount[k] = amount[k] * 10
    manifest.append(dict(id="S9", problem="Payment amounts keyed ten times too large", rows_affected=40))

    # --- Seed: duplicate payment rows (gateway retry).
    dup_idx = rng.choice(len(loan), int(0.004 * len(loan)), replace=False)
    ref = np.array(["TX%010d" % (i + 1) for i in range(len(loan))], dtype=object)
    loan = np.concatenate([loan, loan[dup_idx]])
    pid = np.concatenate([pid, pid[dup_idx]])
    date = np.concatenate([date, date[dup_idx]])
    amount = np.concatenate([amount, amount[dup_idx]])
    channel = np.concatenate([channel, channel[dup_idx]])
    ref = np.concatenate([ref, ref[dup_idx]])
    manifest.append(dict(id="S1", problem="Duplicate payment rows with the same reference", rows_affected=int(len(dup_idx))))
    order = np.argsort(date, kind="stable")
    loan, pid, date, amount, channel, ref = loan[order], pid[order], date[order], amount[order], channel[order], ref[order]

    digital = channel != "CASH"
    # --- Seed: from January 2025 the gateway export is in paise instead of rupees, with no change to the column name.
    jan25 = days(np.datetime64("2025-01-01"))
    switched_rows = digital & (date >= jan25)
    gateway_amount = np.where(digital, np.where(switched_rows, amount.astype(object), rupees(amount).astype(object)), "")
    manifest.append(dict(id="S4", problem="Digital gateway amounts reported in paise from January 2025 (earlier months in rupees)",
                         rows_affected=int(switched_rows.sum())))

    c = ~digital
    write_csv(out / "branch_cash_ledger.csv", ["receipt_no", "loan_id", "receipt_date", "amount_inr"],
              [np.char.replace(ref[c].astype(str), "TX", "RC"), pid[c], dmy(date[c]), rupees(amount[c])])
    write_csv(out / "gateway_payments.csv", ["gateway_ref", "loan_id", "paid_on", "mode", "amount"],
              [np.char.replace(ref[digital].astype(str), "TX", "GW"), pid[digital], iso(date[digital]), channel[digital], gateway_amount[digital]])

    # --- Loan master with seeded problems.
    state = L["state"].astype(object).copy()
    branch = L["branch"].astype(object).copy()
    tn = np.where(state == "Tamil Nadu")[0]
    k = rng.choice(tn, 90, replace=False)
    state[k] = "Tamilnadu"
    manifest.append(dict(id="S8", problem="State name spelled two ways for Tamil Nadu loans", rows_affected=90))
    k = rng.choice(n, 60, replace=False)
    branch[k] = [b.lower() + " " for b in branch[k]]
    manifest.append(dict(id="S7", problem="Branch code in lower case with a trailing space in the loan master", rows_affected=60))

    cols = [L["loan_id"], L["borrower_id"], state, branch, L["product"], L["segment"], iso(L["disb"]),
            L["principal"].astype(str), L["n_inst"].astype(str),
            np.where(L["cycle"] == 7, "WEEKLY", "MONTHLY"), np.char.mod("%.1f", L["rate"] * 100)]
    header = ["loan_id", "borrower_id", "state", "branch_code", "product_code", "borrower_segment", "disbursement_date",
              "principal_inr", "instalment_count", "frequency", "annual_rate_pct"]
    dup = rng.choice(n, 120, replace=False)
    cols = [np.concatenate([c_, c_[dup]]) for c_ in cols]
    manifest.append(dict(id="S2", problem="Duplicate rows in the loan master", rows_affected=120))
    write_csv(out / "loan_master.csv", header, cols)

    # --- Monthly snapshot from the core banking system.
    li, mi = np.where(snap["present"])
    write_csv(out / "core_loan_months.csv",
              ["loan_id", "month_end", "instalments_due", "amount_due_inr", "amount_paid_inr", "days_past_due", "outstanding_principal_inr", "status"],
              [L["loan_id"][li], iso(MONTH_ENDS[mi]), snap["due_cnt"][li, mi].astype(str), rupees(snap["due_amt"][li, mi]),
               rupees(snap["paid"][li, mi]), snap["dpd"][li, mi].astype(str), rupees(snap["outstanding"][li, mi]), snap["status"][li, mi]])

    ref_rows = [(s, c_, nme) for s, lst in STATES.items() for c_, nme in lst]
    write_csv(out / "branches.csv", ["state", "branch_code", "branch_name"], list(zip(*ref_rows)))

    manifest.sort(key=lambda d: d["id"])
    (out / "seeded_problems.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("wrote files to %s in %.0fs" % (out, time.time() - t0))


if __name__ == "__main__":
    main()
