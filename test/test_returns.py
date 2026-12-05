# Test type: Functional & Performance Test
# Validation: Verify NPS/Index return formulas, tax benefits, performance endpoint, and O(N log N) scale
# Command: pytest -v test/test_returns.py

import os
import re
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import Period, ReturnsRequest, app, calculate_returns

client = TestClient(app)


def test_returns_with_q_and_p_logic():
    req = ReturnsRequest(
        transactions=[{"date": "2021-10-01 20:15:00", "amount": 1519}],
        k=[Period(start="2021-10-01 00:00:00", end="2021-10-31 23:59:59")],
        q=[Period(start="2021-10-01 00:00:00", end="2021-10-15 23:59:59", fixed=50)],
        p=[Period(start="2021-10-01 00:00:00", end="2021-10-31 23:59:59", extra=20)],
        wage=50000,
        age=30,
        inflation=5,
    )
    result = calculate_returns(req, rate=0.08, is_nps=False)
    assert result["savingsByDates"][0]["amount"] == 70.0  # fixed=50 + extra=20


def test_nps_returns_matches_challenge_example():
    payload = {
        "age": 29,
        "wage": 50000,
        "inflation": 5.5,
        "q": [{"fixed": 0, "start": "2023-07-01 00:00:00", "end": "2023-07-31 23:59:59"}],
        "p": [{"extra": 25, "start": "2023-10-01 08:00:00", "end": "2023-12-31 19:59:59"}],
        "k": [
            {"start": "2023-01-01 00:00:00", "end": "2023-12-31 23:59:59"},
            {"start": "2023-03-01 00:00:00", "end": "2023-11-30 23:59:59"},
        ],
        "transactions": [
            {"date": "2023-02-28 15:49:20", "amount": 375},
            {"date": "2023-07-01 21:59:00", "amount": 620},
            {"date": "2023-10-12 20:15:30", "amount": 250},
            {"date": "2023-12-17 08:09:45", "amount": 480},
            {"date": "2023-12-17 08:09:45", "amount": -10},
        ],
    }
    resp = client.post("/blackrock/challenge/v1/returns:nps", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["transactionsTotalAmount"] == 1725.0
    assert body["transactionsTotalCeiling"] == 1900.0
    assert body["savingsByDates"] == [
        {
            "start": "2023-01-01 00:00:00",
            "end": "2023-12-31 23:59:59",
            "amount": 145.0,
            "profit": 86.88,
            "taxBenefit": 0.0,
        },
        {
            "start": "2023-03-01 00:00:00",
            "end": "2023-11-30 23:59:59",
            "amount": 75.0,
            "profit": 44.94,
            "taxBenefit": 0.0,
        },
    ]


def test_index_returns_and_nps_tax_benefit_for_high_income():
    payload = {
        "age": 62,  # >= 60 => 5 years investment horizon
        "wage": 100000,  # annual_income = 12,00,000 (15% marginal slab)
        "inflation": 5.0,
        "q": [],
        "p": [{"extra": 10000, "start": "2023-01-01 00:00:00", "end": "2023-12-31 23:59:59"}],
        "k": [{"start": "2023-01-01 00:00:00", "end": "2023-06-30 23:59:59"}],
        "transactions": [
            {"date": "2023-02-01 10:00:00", "amount": 250},  # inside k, ceiling=300
            {"date": "2023-09-01 10:00:00", "amount": 450},  # outside k, ceiling=500
        ],
    }
    nps_resp = client.post("/blackrock/challenge/v1/returns:nps", json=payload)
    idx_resp = client.post("/blackrock/challenge/v1/returns:index", json=payload)
    assert nps_resp.status_code == 200
    assert idx_resp.status_code == 200

    nps = nps_resp.json()
    idx = idx_resp.json()

    # Totals reflect all valid transactions (250 + 450 = 700; 300 + 500 = 800)
    assert nps["transactionsTotalAmount"] == 700.0
    assert nps["transactionsTotalCeiling"] == 800.0

    # Invested in k = 50 + 10000 = 10050; 15% tax slab => taxBenefit = 1507.50
    assert nps["savingsByDates"][0]["amount"] == 10050.0
    assert nps["savingsByDates"][0]["taxBenefit"] == 1507.5

    # Index has no tax benefit and higher profit than NPS
    assert idx["savingsByDates"][0]["taxBenefit"] == 0.0
    assert idx["savingsByDates"][0]["profit"] > nps["savingsByDates"][0]["profit"]


def test_performance_endpoint_format():
    resp = client.get("/blackrock/challenge/v1/performance")
    assert resp.status_code == 200
    body = resp.json()
    assert re.match(r"^\d{2,}:\d{2}:\d{2}\.\d{3}$", body["time"])
    assert re.match(r"^\d+\.\d{2} MB$", body["memory"])
    assert isinstance(body["threads"], int) and body["threads"] >= 1


def test_large_scale_performance_n_log_n():
    base = datetime(2023, 1, 1, 0, 0, 0)
    n = 20_000
    txs = [
        {"date": (base + timedelta(minutes=i * 10)).strftime("%Y-%m-%d %H:%M:%S"), "amount": 250 + (i % 90)}
        for i in range(n)
    ]
    q_periods = [
        Period(
            start=(base + timedelta(minutes=i * 20)).strftime("%Y-%m-%d %H:%M:%S"),
            end=(base + timedelta(minutes=i * 20 + 100)).strftime("%Y-%m-%d %H:%M:%S"),
            fixed=10.0,
        )
        for i in range(5_000)
    ]
    p_periods = [
        Period(
            start=(base + timedelta(minutes=i * 15)).strftime("%Y-%m-%d %H:%M:%S"),
            end=(base + timedelta(minutes=i * 15 + 200)).strftime("%Y-%m-%d %H:%M:%S"),
            extra=5.0,
        )
        for i in range(5_000)
    ]
    k_periods = [
        Period(
            start=(base + timedelta(minutes=i * 30)).strftime("%Y-%m-%d %H:%M:%S"),
            end=(base + timedelta(minutes=i * 30 + 500)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        for i in range(5_000)
    ]
    req = ReturnsRequest(
        age=30,
        wage=50000,
        inflation=5.5,
        q=q_periods,
        p=p_periods,
        k=k_periods,
        transactions=txs,
    )
    t0 = time.perf_counter()
    result = calculate_returns(req, rate=0.0711, is_nps=True)
    elapsed = time.perf_counter() - t0
    assert len(result["savingsByDates"]) == 5_000
    assert elapsed < 3.0, f"Expected O(N log N) execution < 3s, took {elapsed:.2f}s"
