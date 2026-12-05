# Test type: Integration Test
# Validation: Ensure filter applies k-period membership, q/p temporal overrides, and validation rules per spec
# Command: pytest -v test/test_filter.py

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import FilterRequest, Period, app, filter_transactions

client = TestClient(app)


def test_filter_in_k_period():
    req = FilterRequest(
        transactions=[{"date": "2021-10-01 20:15:00", "amount": 1519}],
        k=[Period(start="2021-10-01 00:00:00", end="2021-10-31 23:59:59")],
        q=[],
        p=[],
        wage=50000,
    )
    result = filter_transactions(req)
    assert len(result["valid"]) == 1
    assert result["valid"][0]["inKPeriod"] is True
    assert result["valid"][0]["remanent"] == 81.0


def test_filter_outside_k_period():
    req = FilterRequest(
        transactions=[{"date": "2021-11-01 20:15:00", "amount": 1519}],
        k=[Period(start="2021-10-01 00:00:00", end="2021-10-31 23:59:59")],
        q=[],
        p=[],
        wage=50000,
    )
    result = filter_transactions(req)
    assert len(result["valid"]) == 0
    assert any("does not fall" in tx["message"] for tx in result["invalid"])


def test_filter_endpoint_matches_challenge_example():
    payload = {
        "q": [{"fixed": 0, "start": "2023-07-01 00:00:00", "end": "2023-07-31 23:59:59"}],
        "p": [{"extra": 30, "start": "2023-10-01 00:00:00", "end": "2023-12-31 23:59:59"}],
        "k": [{"start": "2023-01-01 00:00:00", "end": "2023-12-31 23:59:59"}],
        "wage": 50000,
        "transactions": [
            {"date": "2023-02-28 15:49:20", "amount": 375},
            {"date": "2023-07-15 10:30:00", "amount": 620},
            {"date": "2023-10-12 20:15:30", "amount": 250},
            {"date": "2023-10-12 20:15:30", "amount": 250},
            {"date": "2023-12-17 08:09:45", "amount": -480},
        ],
    }
    resp = client.post("/blackrock/challenge/v1/transactions:filter", json=payload)
    assert resp.status_code == 200
    assert resp.json() == {
        "valid": [
            {
                "date": "2023-02-28 15:49:20",
                "amount": 375.0,
                "ceiling": 400.0,
                "remanent": 25.0,
                "inKPeriod": True,
            },
            {
                "date": "2023-10-12 20:15:30",
                "amount": 250.0,
                "ceiling": 300.0,
                "remanent": 80.0,
                "inKPeriod": True,
            },
        ],
        "invalid": [
            {
                "date": "2023-10-12 20:15:30",
                "amount": 250.0,
                "message": "Duplicate transaction",
            },
            {
                "date": "2023-12-17 08:09:45",
                "amount": -480.0,
                "message": "Negative amounts are not allowed",
            },
        ],
    }


def test_filter_overlapping_q_latest_start_and_tiebreak_plus_multiple_p():
    req = FilterRequest(
        transactions=[{"date": "2023-05-15 12:00:00", "amount": 250}],
        q=[
            Period(start="2023-05-01 00:00:00", end="2023-05-31 23:59:59", fixed=10),
            Period(start="2023-05-10 00:00:00", end="2023-05-20 23:59:59", fixed=40),  # latest start, first in list
            Period(start="2023-05-10 00:00:00", end="2023-05-25 23:59:59", fixed=99),  # same start, later in list
        ],
        p=[
            Period(start="2023-05-01 00:00:00", end="2023-05-31 23:59:59", extra=15),
            Period(start="2023-05-15 00:00:00", end="2023-05-15 23:59:59", extra=5),
        ],
        k=[Period(start="2023-01-01 00:00:00", end="2023-12-31 23:59:59")],
        wage=50000,
    )
    result = filter_transactions(req)
    assert len(result["valid"]) == 1
    # q picks fixed=40, then p adds 15 + 5 = 60
    assert result["valid"][0]["remanent"] == 60.0
