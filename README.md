# Hacking India 26: BlackRock Challenge V1

Production-grade FastAPI service implementing automated retirement micro-savings via expense rounding, temporal constraint processing (`q`, `p`, `k` periods), and inflation-adjusted NPS / Index Fund return projections.

## Project Structure

```text
hackathon-project/
├── .github/
│   └── workflows/
│       └── docker-push.yml    # CI/CD workflow for Docker Hub
├── test/                      # Automated unit, integration & functional tests
│   ├── test_filter.py
│   ├── test_returns.py
│   └── test_validator.py
├── main.py                    # FastAPI application and O(N log N) period engine
├── Dockerfile                 # Production container image definition
├── compose.yaml               # Local development Docker Compose setup
├── requirements.txt           # Runtime Python dependencies
└── README.md                  # Setup, usage, and testing documentation
```

## Architecture & Algorithmic Complexity

To support constraints up to $n, q, p, k < 10^6$:
- **Timestamp parsing**: Strict `YYYY-MM-DD HH:mm:ss` validation converted to integer second keys.
- **`q` period overrides**: Sweep-line with a max-heap keyed by `(latest start, earliest input index)` in $O((n + q) \log q)$.
- **`p` period additions**: Sweep-line start/end event accumulation using scaled integer arithmetic (zero floating-point drift) in $O((n + p) \log p)$.
- **`k` period evaluation**: Interval merging + binary search for membership (`/transactions:filter`) and sorted prefix sums + binary search for range totals (`/returns:nps`, `/returns:index`) in $O((n + k) \log(n + k))$.

## Dependencies

Runtime dependencies in `requirements.txt`:
- `fastapi` — REST API framework and OpenAPI schema generation
- `pydantic` (v2) — Request/response validation
- `uvicorn[standard]` — ASGI server
- `psutil` — Process memory metrics for `/performance`

Test dependencies (installed automatically in the Docker image):
- `pytest` — Test runner
- `httpx` — Required by FastAPI `TestClient`

## Running the Project

### Prerequisites
- Docker and Docker Compose (or Python 3.11+ for local execution)

### Option 1: Docker Build & Run (Challenge Standard)

```bash
docker build -t blk-hacking-ind-kiran-as .
docker run -d -p 5477:5477 blk-hacking-ind-kiran-as
```

### Option 2: Docker Compose (Development with Hot Reload)

```bash
docker compose up --build
```

### Option 3: Prebuilt Image from Docker Hub

```bash
docker pull kirankumaras/hackathon-docker:latest
docker run -p 5477:5477 kirankumaras/hackathon-docker:latest
```

### Option 4: Local Python Environment

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 5477
```

The API will be available at `http://localhost:5477` (interactive Swagger docs at `http://localhost:5477/docs`).

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/blackrock/challenge/v1/transactions:parse` | Enrich raw expenses with `ceiling` and `remanent` |
| `POST` | `/blackrock/challenge/v1/transactions:validator` | Validate transactions against negative amounts, limits, duplicates, and wage cap |
| `POST` | `/blackrock/challenge/v1/transactions:filter` | Validate and filter transactions using `q`, `p`, and `k` temporal rules |
| `POST` | `/blackrock/challenge/v1/returns:nps` | Compute inflation-adjusted NPS returns (7.11% p.a.) and tax benefit |
| `POST` | `/blackrock/challenge/v1/returns:index` | Compute inflation-adjusted NIFTY 50 Index returns (14.49% p.a.) |
| `GET` | `/blackrock/challenge/v1/performance` | Report uptime (`HH:mm:ss.SSS`), memory usage (`MB`), and active thread count |

## Running Tests

### Inside Docker (Recommended)

```bash
docker build -t blk-hacking-ind-kiran-as .
docker run --rm blk-hacking-ind-kiran-as pytest -v test/
```

### Locally

```bash
pip install pytest httpx
pytest -v test/
```

Run individual suites:
```bash
pytest test/test_validator.py
pytest test/test_filter.py
pytest test/test_returns.py
```

## CI/CD Pipeline

[.github/workflows/docker-push.yml](.github/workflows/docker-push.yml) automatically builds and pushes `hackathon-docker:latest` to Docker Hub on pushes to `main`.
