# Test type: Unit & API Test
# Validation: Verify parse endpoint and validator rules (negatives, duplicates, limits, wage cap, preserved fields)
# Command: pytest -v test/test_validator.py

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import (
    SimpleTransaction,
    Transaction,
    app,
    validate_and_enrich_transactions,
    validate_transaction_records,
)

client = TestClient(app)


def test_parse_endpoint_matches_challenge_example():
    payload = [
        {"date": "2023-10-12 20:15:30", "amount": 250},
        {"date": "2023-02-28 15:49:20", "amount": 375},
        {"date": "2023-07-01 21:59:00", "amount": 620},
        {"date": "2023-12-17 08:09:45", "amount": 480},
    ]
    resp = client.post("/blackrock/challenge/v1/transactions:parse", json=payload)
    assert resp.status_code == 200
    assert resp.json() == [
        {"date": "2023-10-12 20:15:30", "amount": 250.0, "ceiling": 300.0, "remanent": 50.0},
        {"date": "2023-02-28 15:49:20", "amount": 375.0, "ceiling": 400.0, "remanent": 25.0},
        {"date": "2023-07-01 21:59:00", "amount": 620.0, "ceiling": 700.0, "remanent": 80.0},
        {"date": "2023-12-17 08:09:45", "amount": 480.0, "ceiling": 500.0, "remanent": 20.0},
    ]


def test_parse_endpoint_invalid_date_returns_422():
    resp = client.post(
        "/blackrock/challenge/v1/transactions:parse",
        json=[{"date": "2023-02-30 10:00:00", "amount": 250}],
    )
    assert resp.status_code == 422


def test_negative_amount():
    txs = [SimpleTransaction(date="2021-10-01 20:15:00", amount=-500)]
    result = validate_and_enrich_transactions(txs, wage=50000)
    assert len(result["valid"]) == 0
    assert len(result["invalid"]) == 1
    assert "Negative amounts" in result["invalid"][0]["message"]


def test_duplicate_timestamp_transaction():
    txs = [
        SimpleTransaction(date="2021-10-01 20:15:00", amount=500),
        SimpleTransaction(date="2021-10-01 20:15:00", amount=650),
    ]
    result = validate_and_enrich_transactions(txs, wage=50000)
    assert len(result["valid"]) == 1
    assert any("Duplicate" in tx["message"] for tx in result["invalid"])


def test_amount_exceeds_max_limit():
    txs = [SimpleTransaction(date="2021-10-01 20:15:00", amount=500000)]
    result = validate_and_enrich_transactions(txs, wage=50000)
    assert len(result["valid"]) == 0
    assert "500000" in result["invalid"][0]["message"]


def test_remanent_exceeds_wage_cap():
    # Monthly wage = 50 => annual income = 600 => 10% cap = 60.
    # Two valid transactions with remanents 99 + 99 = 198 > 60.
    txs = [
        SimpleTransaction(date="2021-10-01 20:15:00", amount=1),
        SimpleTransaction(date="2021-10-02 20:15:00", amount=101),
    ]
    result = validate_and_enrich_transactions(txs, wage=50)
    assert len(result["valid"]) == 0
    assert len(result["invalid"]) == 2
    assert all("exceeds" in tx["message"] for tx in result["invalid"])


def test_invalid_transactions_do_not_trigger_wage_cap_for_valid_ones():
    # Cap = 10% of (50 * 12) = 60. Valid remanent is 50 (<= 60); duplicate adds another 50 if miscounted.
    txs = [
        SimpleTransaction(date="2021-10-01 20:15:00", amount=250),
        SimpleTransaction(date="2021-10-01 20:15:00", amount=250),
    ]
    result = validate_and_enrich_transactions(txs, wage=50)
    assert len(result["valid"]) == 1
    assert len(result["invalid"]) == 1
    assert "Duplicate" in result["invalid"][0]["message"]


def test_validator_endpoint_matches_challenge_example_and_preserves_fields():
    payload = {
        "wage": 50000,
        "transactions": [
            {"date": "2023-01-15 10:30:00", "amount": 2000, "ceiling": 300, "remanent": 50},
            {"date": "2023-03-20 14:45:00", "amount": 3500, "ceiling": 400, "remanent": 70},
            {"date": "2023-06-10 09:15:00", "amount": 1500, "ceiling": 200, "remanent": 30},
            {"date": "2023-07-10 09:15:00", "amount": -250, "ceiling": 200, "remanent": 30},
        ],
    }
    resp = client.post("/blackrock/challenge/v1/transactions:validator", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] == [
        {"date": "2023-01-15 10:30:00", "amount": 2000.0, "ceiling": 300.0, "remanent": 50.0},
        {"date": "2023-03-20 14:45:00", "amount": 3500.0, "ceiling": 400.0, "remanent": 70.0},
        {"date": "2023-06-10 09:15:00", "amount": 1500.0, "ceiling": 200.0, "remanent": 30.0},
    ]
    assert body["invalid"] == [
        {
            "date": "2023-07-10 09:15:00",
            "amount": -250.0,
            "ceiling": 200.0,
            "remanent": 30.0,
            "message": "Negative amounts are not allowed",
        }
    ]
