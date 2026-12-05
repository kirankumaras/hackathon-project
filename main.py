import heapq
import math
import os
import threading
import time
from bisect import bisect_left, bisect_right
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import psutil
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, field_validator

app = FastAPI(title="Hacking India 26: BlackRock Challenge V1")

# ---------------------------------------------------------
# Constants & Process Tracking
# ---------------------------------------------------------

APP_START_TIME = time.perf_counter()

MAX_AMOUNT = 500_000.0
NPS_ANNUAL_RATE = 0.0711
INDEX_ANNUAL_RATE = 0.1449
NPS_MAX_DEDUCTION = 200_000.0
EXTRA_SCALE = 1_000_000  # Fixed-point scale for drift-free p-period sweep sums

# ---------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------


def parse_date(date_str: str) -> datetime:
    """Parse 'YYYY-MM-DD HH:mm:ss' into a validated datetime object."""
    if not isinstance(date_str, str) or len(date_str) != 19:
        raise ValueError(f"Invalid date-time format (expected YYYY-MM-DD HH:mm:ss): {date_str}")
    if (
        date_str[4] != "-"
        or date_str[7] != "-"
        or date_str[10] != " "
        or date_str[13] != ":"
        or date_str[16] != ":"
    ):
        raise ValueError(f"Invalid date-time format (expected YYYY-MM-DD HH:mm:ss): {date_str}")
    try:
        return datetime(
            int(date_str[0:4]),
            int(date_str[5:7]),
            int(date_str[8:10]),
            int(date_str[11:13]),
            int(date_str[14:16]),
            int(date_str[17:19]),
        )
    except ValueError:
        raise ValueError(f"Invalid date-time format or non-existent date: {date_str}")


def parse_timestamp_key(date_str: str) -> int:
    """Convert a validated timestamp string into a monotonic integer second key."""
    dt = parse_date(date_str)
    return dt.toordinal() * 86400 + dt.hour * 3600 + dt.minute * 60 + dt.second


def calc_ceiling_and_remanent(amount: float) -> Tuple[float, float]:
    """Round expense up to the next multiple of 100 and compute remanent."""
    ceiling = float(math.ceil(amount / 100.0) * 100)
    remanent = round(ceiling - amount, 2)
    return ceiling, remanent


# ---------------------------------------------------------
# Models based on Challenge Specs
# ---------------------------------------------------------


class Period(BaseModel):
    start: str
    end: str
    fixed: Optional[float] = 0.0
    extra: Optional[float] = 0.0

    @field_validator("start", "end")
    @classmethod
    def validate_dates(cls, v: str) -> str:
        parse_date(v)
        return v


class SimpleTransaction(BaseModel):
    date: str
    amount: float
    ceiling: Optional[float] = None
    remanent: Optional[float] = None


class Transaction(BaseModel):
    """Used for parse output and validator input/output."""
    date: str
    amount: float
    ceiling: float
    remanent: float


class ValidatorRequest(BaseModel):
    wage: float
    transactions: List[Transaction]


class FilterRequest(BaseModel):
    q: List[Period] = []
    p: List[Period] = []
    k: List[Period] = []
    wage: Optional[float] = 0.0
    transactions: List[SimpleTransaction]


class ReturnsRequest(BaseModel):
    """Input structure for NPS and Index returns as per Challenge Doc."""
    age: int
    wage: float
    inflation: float
    q: List[Period] = []
    p: List[Period] = []
    k: List[Period] = []
    transactions: List[SimpleTransaction]


# ---------------------------------------------------------
# Logic Engines (O((n + q + p + k) log(n + q + p + k)))
# ---------------------------------------------------------


def calculate_tax(income: float) -> float:
    """Simplified progressive tax calculation per Challenge specification."""
    if income <= 700_000:
        return 0.0
    tax = 0.0
    curr = income
    if curr > 1_500_000:
        tax += (curr - 1_500_000) * 0.30
        curr = 1_500_000
    if curr > 1_200_000:
        tax += (curr - 1_200_000) * 0.20
        curr = 1_200_000
    if curr > 1_000_000:
        tax += (curr - 1_000_000) * 0.15
        curr = 1_000_000
    if curr > 700_000:
        tax += (curr - 700_000) * 0.10
    return tax


def compute_ceiling_and_remanent(expenses: List[SimpleTransaction]) -> List[Transaction]:
    """Enrich raw expenses with ceiling and remanent values."""
    result: List[Transaction] = []
    for e in expenses:
        parse_date(e.date)
        ceiling, remanent = calc_ceiling_and_remanent(e.amount)
        result.append(
            Transaction(
                date=e.date,
                amount=e.amount,
                ceiling=ceiling,
                remanent=remanent,
            )
        )
    return result


def validate_transaction_records(
    transactions: List[Transaction],
    wage: float = 0.0,
) -> Dict[str, List[Any]]:
    """
    Validate pre-enriched Transaction records while preserving caller-provided
    ceiling and remanent values (per /transactions:validator spec):
    - Valid timestamp format
    - Negative amounts are not allowed
    - Amount must be < 500,000
    - Duplicate timestamps are not allowed (t_i != t_j)
    - Cumulative remanent across valid transactions must not exceed 10% of annual wage
      (capped at 200,000) when wage > 0
    """
    valid: List[Transaction] = []
    invalid: List[Dict[str, Any]] = []
    seen_dates = set()

    for tx in transactions:
        tx_dict = tx.model_dump()
        try:
            parse_date(tx.date)
        except ValueError as exc:
            invalid.append({**tx_dict, "message": str(exc)})
            continue

        if tx.amount < 0:
            invalid.append({**tx_dict, "message": "Negative amounts are not allowed"})
        elif tx.amount >= MAX_AMOUNT:
            invalid.append({**tx_dict, "message": f"Amount must be less than {int(MAX_AMOUNT)}"})
        elif tx.date in seen_dates:
            invalid.append({**tx_dict, "message": "Duplicate transaction"})
        else:
            seen_dates.add(tx.date)
            valid.append(tx)

    if wage > 0 and valid:
        max_remanent = min(wage * 12 * 0.10, NPS_MAX_DEDUCTION)
        total_remanent = round(sum(tx.remanent for tx in valid), 2)
        if total_remanent > max_remanent:
            invalid.extend(
                [
                    {
                        **tx.model_dump(),
                        "message": (
                            f"Total remanent {total_remanent} exceeds maximum allowed "
                            f"investment limit ({max_remanent})"
                        ),
                    }
                    for tx in valid
                ]
            )
            valid = []

    return {"valid": valid, "invalid": invalid}


def validate_and_enrich_transactions(
    transactions: List[SimpleTransaction],
    wage: float = 0.0,
) -> Dict[str, List[Any]]:
    """
    Validate SimpleTransaction records and enrich valid entries with ceiling & remanent.
    Invalid entries retain {date, amount, message}.
    """
    valid: List[Transaction] = []
    invalid: List[Dict[str, Any]] = []
    seen_dates = set()

    for tx in transactions:
        try:
            parse_date(tx.date)
        except ValueError as exc:
            invalid.append({"date": tx.date, "amount": tx.amount, "message": str(exc)})
            continue

        if tx.amount < 0:
            invalid.append(
                {
                    "date": tx.date,
                    "amount": tx.amount,
                    "message": "Negative amounts are not allowed",
                }
            )
        elif tx.amount >= MAX_AMOUNT:
            invalid.append(
                {
                    "date": tx.date,
                    "amount": tx.amount,
                    "message": f"Amount must be less than {int(MAX_AMOUNT)}",
                }
            )
        elif tx.date in seen_dates:
            invalid.append(
                {
                    "date": tx.date,
                    "amount": tx.amount,
                    "message": "Duplicate transaction",
                }
            )
        else:
            seen_dates.add(tx.date)
            ceiling, remanent = calc_ceiling_and_remanent(tx.amount)
            valid.append(
                Transaction(
                    date=tx.date,
                    amount=tx.amount,
                    ceiling=ceiling,
                    remanent=remanent,
                )
            )

    if wage > 0 and valid:
        max_remanent = min(wage * 12 * 0.10, NPS_MAX_DEDUCTION)
        total_remanent = round(sum(tx.remanent for tx in valid), 2)
        if total_remanent > max_remanent:
            invalid.extend(
                [
                    {
                        "date": tx.date,
                        "amount": tx.amount,
                        "message": (
                            f"Total remanent {total_remanent} exceeds maximum allowed "
                            f"investment limit ({max_remanent})"
                        ),
                    }
                    for tx in valid
                ]
            )
            valid = []

    return {"valid": valid, "invalid": invalid}


def apply_q_and_p_periods(
    tx_timestamps: List[int],
    base_remanents: List[float],
    q_list: List[Period],
    p_list: List[Period],
) -> List[float]:
    """
    Apply Q (override) and P (additive) period rules across all transactions in
    O((n + q + p) log(n + q + p)) using sweep-line + max-heap for Q and
    sweep-line difference events for P.
    """
    n = len(tx_timestamps)
    if n == 0:
        return []

    order = sorted(range(n), key=tx_timestamps.__getitem__)
    remanents = list(base_remanents)

    # Step 2: Q Override (latest start wins; tie-break by first in input list)
    if q_list:
        q_events: List[Tuple[int, int, int, float]] = []
        for idx, q in enumerate(q_list):
            q_s = parse_timestamp_key(q.start)
            q_e = parse_timestamp_key(q.end)
            if q_s <= q_e:
                fixed_val = 0.0 if q.fixed is None else float(q.fixed)
                q_events.append((q_s, idx, q_e, fixed_val))
        q_events.sort(key=lambda item: (item[0], item[1]))

        # Min-heap keyed by (-start_ts, original_idx) => latest start, earliest index
        q_heap: List[Tuple[int, int, int, float]] = []
        qi = 0
        q_len = len(q_events)

        for tx_idx in order:
            ts = tx_timestamps[tx_idx]
            while qi < q_len and q_events[qi][0] <= ts:
                q_s, orig_idx, q_e, fixed_val = q_events[qi]
                if q_e >= ts:
                    heapq.heappush(q_heap, (-q_s, orig_idx, q_e, fixed_val))
                qi += 1
            while q_heap and q_heap[0][2] < ts:
                heapq.heappop(q_heap)
            if q_heap:
                remanents[tx_idx] = q_heap[0][3]

    # Step 3: P Addition (cumulative across all matching p periods)
    if p_list:
        p_starts: List[Tuple[int, int]] = []
        p_ends: List[Tuple[int, int]] = []
        for p in p_list:
            p_s = parse_timestamp_key(p.start)
            p_e = parse_timestamp_key(p.end)
            if p_s <= p_e:
                extra_val = 0.0 if p.extra is None else float(p.extra)
                scaled_extra = round(extra_val * EXTRA_SCALE)
                if scaled_extra != 0:
                    p_starts.append((p_s, scaled_extra))
                    p_ends.append((p_e, scaled_extra))

        if p_starts:
            p_starts.sort(key=lambda item: item[0])
            p_ends.sort(key=lambda item: item[0])

            running_extra = 0
            si = 0
            ei = 0
            s_len = len(p_starts)
            e_len = len(p_ends)

            for tx_idx in order:
                ts = tx_timestamps[tx_idx]
                while si < s_len and p_starts[si][0] <= ts:
                    running_extra += p_starts[si][1]
                    si += 1
                while ei < e_len and p_ends[ei][0] < ts:
                    running_extra -= p_ends[ei][1]
                    ei += 1
                if running_extra:
                    remanents[tx_idx] = round(
                        remanents[tx_idx] + (running_extra / EXTRA_SCALE), 2
                    )

    return remanents


def merge_k_intervals(k_list: List[Period]) -> Tuple[List[int], List[int]]:
    """Merge overlapping k-period intervals into sorted disjoint (starts, ends) arrays."""
    raw: List[Tuple[int, int]] = []
    for k in k_list:
        k_s = parse_timestamp_key(k.start)
        k_e = parse_timestamp_key(k.end)
        if k_s <= k_e:
            raw.append((k_s, k_e))
    if not raw:
        return [], []

    raw.sort()
    merged_starts = [raw[0][0]]
    merged_ends = [raw[0][1]]
    for start, end in raw[1:]:
        if start <= merged_ends[-1]:
            if end > merged_ends[-1]:
                merged_ends[-1] = end
        else:
            merged_starts.append(start)
            merged_ends.append(end)
    return merged_starts, merged_ends


def is_in_merged_intervals(ts: int, starts: List[int], ends: List[int]) -> bool:
    """O(log k) membership test in merged disjoint inclusive intervals."""
    if not starts:
        return False
    idx = bisect_right(starts, ts) - 1
    return idx >= 0 and ts <= ends[idx]


def process_remanent_logic(
    tx_date: str,
    tx_amount: float,
    q_list: List[Period],
    p_list: List[Period],
) -> float:
    """Single-transaction wrapper applying rounding, Q override, and P addition."""
    ts = parse_timestamp_key(tx_date)
    _, base_rem = calc_ceiling_and_remanent(tx_amount)
    return apply_q_and_p_periods([ts], [base_rem], q_list, p_list)[0]


# ---------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------


@app.post("/blackrock/challenge/v1/transactions:parse")
def parse_transactions(expenses: List[SimpleTransaction]) -> List[Transaction]:
    """Parse expenses into transactions enriched with ceiling and remanent."""
    try:
        return compute_ceiling_and_remanent(expenses)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/blackrock/challenge/v1/transactions:validator")
def validate_transactions(req: ValidatorRequest) -> Dict[str, List[Any]]:
    """Validate pre-enriched transactions against wage and financial constraints."""
    return validate_transaction_records(req.transactions, wage=req.wage)


@app.post("/blackrock/challenge/v1/transactions:filter")
def filter_transactions(req: FilterRequest) -> Dict[str, List[Any]]:
    """Validate transactions and apply temporal constraints (q, p, k periods)."""
    validation = validate_and_enrich_transactions(req.transactions)
    valid_txs: List[Transaction] = validation["valid"]
    invalid: List[Dict[str, Any]] = validation["invalid"]

    if not valid_txs:
        return {"valid": [], "invalid": invalid}

    tx_timestamps = [parse_timestamp_key(tx.date) for tx in valid_txs]
    base_remanents = [tx.remanent for tx in valid_txs]
    adjusted_remanents = apply_q_and_p_periods(tx_timestamps, base_remanents, req.q, req.p)

    k_starts, k_ends = merge_k_intervals(req.k)

    valid_output: List[Dict[str, Any]] = []
    for tx, ts, rem in zip(valid_txs, tx_timestamps, adjusted_remanents):
        in_k = is_in_merged_intervals(ts, k_starts, k_ends)
        if not in_k:
            invalid.append(
                {
                    "date": tx.date,
                    "amount": tx.amount,
                    "message": "Transaction does not fall within any k-period",
                }
            )
        elif rem > 0:
            valid_output.append(
                {
                    "date": tx.date,
                    "amount": tx.amount,
                    "ceiling": tx.ceiling,
                    "remanent": round(rem, 2),
                    "inKPeriod": True,
                }
            )

    return {"valid": valid_output, "invalid": invalid}


def calculate_returns(req: ReturnsRequest, rate: float, is_nps: bool) -> Dict[str, Any]:
    """Compute inflation-adjusted compound returns grouped by k periods in O((n+q+p+k) log N)."""
    validation = validate_and_enrich_transactions(req.transactions)
    valid_txs: List[Transaction] = validation["valid"]

    total_amount = round(sum(tx.amount for tx in valid_txs), 2)
    total_ceiling = round(sum(tx.ceiling for tx in valid_txs), 2)

    tx_timestamps = [parse_timestamp_key(tx.date) for tx in valid_txs]
    base_remanents = [tx.remanent for tx in valid_txs]
    adjusted_remanents = apply_q_and_p_periods(tx_timestamps, base_remanents, req.q, req.p)

    # Sort by timestamp and build prefix sums for O(log n) k-period range queries
    paired = sorted(zip(tx_timestamps, adjusted_remanents), key=lambda pair: pair[0])
    sorted_ts = [pair[0] for pair in paired]
    prefix_rem = [0.0] * (len(paired) + 1)
    running_sum = 0.0
    for i, (_, rem) in enumerate(paired):
        running_sum += rem
        prefix_rem[i + 1] = running_sum

    years = 60 - req.age if req.age < 60 else 5
    annual_income = req.wage * 12
    growth_factor = (1.0 + rate) ** years
    inflation_factor = (1.0 + (req.inflation / 100.0)) ** years
    base_tax = calculate_tax(annual_income) if is_nps else 0.0

    savings_by_dates: List[Dict[str, Any]] = []
    for k in req.k:
        k_s = parse_timestamp_key(k.start)
        k_e = parse_timestamp_key(k.end)
        if k_s <= k_e and sorted_ts:
            left = bisect_left(sorted_ts, k_s)
            right = bisect_right(sorted_ts, k_e)
            k_sum = prefix_rem[right] - prefix_rem[left]
        else:
            k_sum = 0.0

        nominal_fv = k_sum * growth_factor
        real_fv = nominal_fv / inflation_factor

        tax_benefit = 0.0
        if is_nps and k_sum > 0:
            deduction = min(k_sum, 0.10 * annual_income, NPS_MAX_DEDUCTION)
            tax_benefit = base_tax - calculate_tax(annual_income - deduction)

        savings_by_dates.append(
            {
                "start": k.start,
                "end": k.end,
                "amount": round(k_sum, 2),
                "profit": round(real_fv - k_sum, 2),
                "taxBenefit": round(tax_benefit, 2),
            }
        )

    return {
        "transactionsTotalAmount": total_amount,
        "transactionsTotalCeiling": total_ceiling,
        "savingsByDates": savings_by_dates,
    }


@app.post("/blackrock/challenge/v1/returns:nps")
def nps_returns(req: ReturnsRequest) -> Dict[str, Any]:
    """Calculate NPS returns at 7.11% annual interest with tax benefit."""
    return calculate_returns(req, NPS_ANNUAL_RATE, True)


@app.post("/blackrock/challenge/v1/returns:index")
def index_returns(req: ReturnsRequest) -> Dict[str, Any]:
    """Calculate Index Fund (NIFTY 50) returns at 14.49% annual interest."""
    return calculate_returns(req, INDEX_ANNUAL_RATE, False)


@app.get("/blackrock/challenge/v1/performance")
def performance() -> Dict[str, Any]:
    """Report system execution metrics (uptime, memory usage, active threads)."""
    elapsed = time.perf_counter() - APP_START_TIME
    hours, rem = divmod(elapsed, 3600)
    minutes, seconds = divmod(rem, 60)
    ms = int((seconds - int(seconds)) * 1000)

    proc = psutil.Process(os.getpid())
    return {
        "time": f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}.{ms:03d}",
        "memory": f"{proc.memory_info().rss / (1024 * 1024):.2f} MB",
        "threads": threading.active_count(),
    }
