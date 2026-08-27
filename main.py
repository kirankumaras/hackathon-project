import time
import psutil
import threading
import os
import math
from datetime import datetime
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional, Dict

app = FastAPI(title="Hacking India 26: BlackRock Challenge V1")

# ---------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------

def parse_date(date_str: str) -> datetime:
    """Parse date string into datetime object with validation."""
    try:
        return datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise ValueError(f"Invalid date-time format or non-existent date: {date_str}")

# ---------------------------------------------------------
# Models based on Challenge Specs
# ---------------------------------------------------------

class Period(BaseModel):
    start: str
    end: str
    fixed: Optional[float] = 0.0
    extra: Optional[float] = 0.0

    @classmethod
    @field_validator('start', 'end')
    def validate_dates(cls, v):
        parse_date(v)  # ensures validity
        return v

class SimpleTransaction(BaseModel):
    date: str
    amount: float

class Transaction(BaseModel):
    """Used specifically for Validator  endpoint"""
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
    transactions: List[SimpleTransaction]

class ReturnsRequest(BaseModel):
    """Input structure for NPS and Index returns as per Challenge Doc"""
    age: int
    wage: float
    inflation: float
    q: List[Period] = []
    p: List[Period] = []
    k: List[Period] = []
    transactions: List[SimpleTransaction]

# ---------------------------------------------------------
# Logic Engines
# ---------------------------------------------------------

def calculate_tax(income: float) -> float:
    """Simplified progressive tax calculation."""
    if income <= 700000:
        return 0
    tax = 0
    curr = income
    if curr > 1500000:
        tax += (curr - 1500000) * 0.30
        curr = 1500000
    if curr > 1200000:
        tax += (curr - 1200000) * 0.20
        curr = 1200000
    if curr > 1000000:
        tax += (curr - 1000000) * 0.15
        curr = 1000000
    if curr > 700000:
        tax += (curr - 700000) * 0.10
    return tax


def compute_ceiling_and_remanent(expenses: List[SimpleTransaction]) -> List[Transaction]:
    return [
        Transaction(
            date=e.date,
            amount=e.amount,
            ceiling=float(math.ceil(e.amount / 100) * 100),
            remanent=round((math.ceil(e.amount / 100) * 100) - e.amount, 2)
        )
        for e in expenses
    ]

def validate_and_enrich_transactions(
    transactions: List[SimpleTransaction],
    wage: float = 0.0
) -> Dict[str, List[Dict]]:
    """
    Validates transactions:
    - Negative amounts not allowed
    - Duplicate transactions not allowed
    - Total remanent across all transactions must not exceed 10% of wage
    Enriches with ceiling/remanent values.
    """
    valid, invalid, seen = [], [], set()

    enriched = compute_ceiling_and_remanent(transactions)

    # Rule: total remanent must not exceed 10% of wage
    max_remanent = wage * 0.10 if wage > 0 else float("inf")

    for tx in enriched:
        key = (tx.date, tx.amount)

        if tx.amount < 0:
            invalid.append({**tx.model_dump(), "message": "Negative amounts are not allowed"})
        elif key in seen:
            invalid.append({**tx.model_dump(), "message": "Duplicate transaction"})
        else:
            seen.add(key)
            valid.append(tx)

    total_remanent = sum(tx.remanent for tx in valid)

    # If total remanent exceeds wage threshold, mark all as invalid
    if total_remanent > max_remanent:
        invalid.extend([{**tx.model_dump(), "message": f"Total remanent {total_remanent} exceeds 10% of wage ({max_remanent})"} for tx in valid])
        valid = []

    return {"valid": valid, "invalid": invalid}


def process_remanent_logic(tx_dt: datetime, tx_amount: float, parsed_q: List[Dict], parsed_p: List[Dict]) -> float:
    """Applies Q override and P addition logic for remanent (returns only)."""
    # Step 1: Rounding
    ceiling = math.ceil(tx_amount / 100) * 100
    rem = round(ceiling - tx_amount, 2)

    # Step 2: Q Override (latest start wins)
    matching_q = [q for q in parsed_q if q['start_dt'] <= tx_dt <= q['end_dt']]
    if matching_q:
        matching_q.sort(key=lambda x: x['start_str'], reverse=True)
        rem = matching_q[0]['fixed']

    # Step 3: P Addition
    for p in parsed_p:
        if p['start_dt'] <= tx_dt <= p['end_dt']:
            rem += p['extra']

    return rem
# ---------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------


@app.post("/blackrock/challenge/v1/transactions:parse")
def parse_transactions(expenses: List[SimpleTransaction]):
    """Parse transactions into ceiling and remanent values using shared logic."""
    return compute_ceiling_and_remanent(expenses)

@app.post("/blackrock/challenge/v1/transactions:validator")
def validate_transactions(req: ValidatorRequest):
    result = validate_and_enrich_transactions(
        [SimpleTransaction(date=tx.date, amount=tx.amount) for tx in req.transactions],
        wage=req.wage 
    )
    return result

@app.post("/blackrock/challenge/v1/transactions:filter")
def filter_transactions(req: FilterRequest):
    # Step 1: Validate and enrich transactions
    result = validate_and_enrich_transactions([
        SimpleTransaction(date=tx.date, amount=tx.amount)
        for tx in req.transactions
    ])

    valid, invalid = [], result["invalid"]

    # Pre-parse K, Q, P periods for performance
    parsed_k = [{'start_dt': parse_date(k.start), 'end_dt': parse_date(k.end)} for k in req.k]
    parsed_q = [{'start_dt': parse_date(q.start), 'end_dt': parse_date(q.end), 'start_str': q.start, 'fixed': q.fixed} for q in req.q]
    parsed_p = [{'start_dt': parse_date(p.start), 'end_dt': parse_date(p.end), 'extra': p.extra} for p in req.p]

    # Step 2: Apply k-period filtering + Q/P remanent logic
    for tx in result["valid"]:
        tx_dt = parse_date(tx.date)
        in_k = any(k['start_dt'] <= tx_dt <= k['end_dt'] for k in parsed_k)

        if in_k:
            # Apply Q/P rules if transaction date falls in those ranges
            rem = process_remanent_logic(tx_dt, tx.amount, parsed_q, parsed_p)

            valid.append({
                **tx.model_dump(),
                "inKPeriod": True,
                "remanent": rem
            })
        else:
            invalid.append({
                **tx.model_dump(),
                "message": "Transaction does not fall within any k-period"
            })

    return {"valid": valid, "invalid": invalid}


def calculate_returns(req: ReturnsRequest, rate: float, is_nps: bool):
    # Step 1: Validate and enrich transactions (basic rounding first)
    validation_result = validate_and_enrich_transactions([
        SimpleTransaction(date=tx.date, amount=tx.amount)
        for tx in req.transactions
    ], wage=req.wage)
    valid_transactions = validation_result["valid"]

    # Pre-parse K, Q, P periods for performance
    parsed_k = [{'start_dt': parse_date(k.start), 'end_dt': parse_date(k.end), 'start_str': k.start, 'end_str': k.end} for k in req.k]
    parsed_q = [{'start_dt': parse_date(q.start), 'end_dt': parse_date(q.end), 'start_str': q.start, 'fixed': q.fixed} for q in req.q]
    parsed_p = [{'start_dt': parse_date(p.start), 'end_dt': parse_date(p.end), 'extra': p.extra} for p in req.p]

    # Step 2: Apply k-period filtering + Q/P remanent logic
    filtered_transactions = []
    for tx in valid_transactions:
        tx_dt = parse_date(tx.date)
        if any(k['start_dt'] <= tx_dt <= k['end_dt'] for k in parsed_k):
            rem = process_remanent_logic(tx_dt, tx.amount, parsed_q, parsed_p)
            filtered_transactions.append(
                Transaction(
                    date=tx.date,
                    amount=tx.amount,
                    ceiling=tx.ceiling,
                    remanent=rem
                )
            )

    # Step 3: Compute returns
    processed_txs = []
    total_ceiling = sum(tx.ceiling for tx in filtered_transactions)
    years = 60 - req.age if req.age < 60 else 5
    annual_income = req.wage * 12

    nominal_factor = (1 + rate) ** years
    real_factor = (1 + (req.inflation / 100)) ** years

    for tx in filtered_transactions:
        processed_txs.append({
            "dt": parse_date(tx.date),
            "rem": tx.remanent
        })

    savings_by_dates = []
    for k in parsed_k:
        k_s, k_e = k['start_dt'], k['end_dt']
        k_sum = sum(t['rem'] for t in processed_txs if k_s <= t['dt'] <= k_e)

        nominal_fv = k_sum * nominal_factor
        real_fv = nominal_fv / real_factor

        tax_benefit = 0
        if is_nps:
            deduction = min(k_sum, 0.10 * annual_income, 200000)
            tax_benefit = calculate_tax(annual_income) - calculate_tax(annual_income - deduction)

        savings_by_dates.append({
            "start": k['start_str'],
            "end": k['end_str'],
            "amount": round(k_sum, 2),
            "profit": round(real_fv - k_sum, 2),
            "taxBenefit": round(tax_benefit, 2)
        })

    return {
        "transactionsTotalAmount": sum(tx.amount for tx in valid_transactions),
        "transactionsTotalCeiling": total_ceiling,
        "savingsByDates": savings_by_dates
    }

@app.post("/blackrock/challenge/v1/returns:nps")
def nps_returns(req: ReturnsRequest):
    return calculate_returns(req, 0.0711, True)

@app.post("/blackrock/challenge/v1/returns:index")
def index_returns(req: ReturnsRequest):
    return calculate_returns(req, 0.1449, False)

@app.get("/blackrock/challenge/v1/performance")
def performance():
    """Report system performance metrics."""
    proc = psutil.Process(os.getpid())
    return {
        "time": datetime.now().strftime("%H:%M:%S.%f")[:-3],
        "memory": f"{proc.memory_info().rss / (1024 * 1024):.2f} MB",
        "threads": threading.active_count(),
        "cpu": proc.cpu_percent(interval=0.1)
    }