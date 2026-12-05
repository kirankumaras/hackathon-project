# Hacking India 26: BlackRock Challenge V1

Production-grade FastAPI service implementing automated retirement micro-savings via expense rounding, temporal constraint processing (`q`, `p`, `k` periods), and inflation-adjusted NPS / Index Fund return projections.

## Project Structure

```text
hackathon-project/
├── .github/
│   └── workflows/
│       └── docker-push.yml    # CI/CD: single build -> pytest -> push to Docker Hub
├── test/                      # Automated unit, integration & functional tests
│   ├── test_filter.py
│   ├── test_returns.py
│   └── test_validator.py
├── main.py                    # FastAPI application and O(N log N) period engine
├── Dockerfile                 # Production container image definition
├── compose.yaml               # Local development Docker Compose setup
├── requirements.txt           # Runtime Python dependencies
├── .gitignore                 # Ignored bytecode, caches, virtualenvs, and OS files
└── README.md                  # Setup, usage, testing, and cleanup documentation
```

## Architecture & Algorithmic Complexity

To support constraints up to $n, q, p, k < 10^6$:
- **Timestamp parsing**: Strict `YYYY-MM-DD HH:mm:ss` validation converted to monotonic integer second keys.
- **`q` period overrides**: Sweep-line with a max-heap keyed by `(latest start, earliest input index)` in $O((n + q) \log q)$.
- **`p` period additions**: Sweep-line start/end event accumulation using scaled integer arithmetic (zero floating-point drift) in $O((n + p) \log p)$.
- **`k` period evaluation**: Interval merging + binary search for membership (`/transactions:filter`) and sorted prefix sums + binary search for range totals (`/returns:nps`, `/returns:index`) in $O((n + k) \log(n + k))$.

## Prerequisites & Dependencies

### Prerequisites
- **Docker** and **Docker Compose** (recommended), or
- **Python 3.11+** for running locally without Docker

### Dependencies
- **Runtime** (`requirements.txt`): `fastapi`, `pydantic` (v2), `uvicorn[standard]`, `psutil`
- **Testing** (preinstalled in the Docker image): `pytest`, `httpx`

---

## Step-by-Step Setup & Running

### Option 1: Clone & Build Locally (Challenge Standard)

```bash
# 1. Clone the repository
git clone https://github.com/kirankumaras/hackathon-project.git
cd hackathon-project

# 2. Build image using challenge naming convention
docker build -t blk-hacking-ind-kiran-as .

# 3. Run automated tests inside the built image
docker run --rm blk-hacking-ind-kiran-as pytest -v test/

# 4a. Start API in foreground (stops & auto-removes container on Ctrl+C)
docker run --rm --name blk-api -p 5477:5477 blk-hacking-ind-kiran-as

# 4b. Or start API in background (detached — Ctrl+C does NOT stop it)
docker run -d --name blk-api -p 5477:5477 blk-hacking-ind-kiran-as
docker logs -f blk-api              # Ctrl+C only exits log view

# 5. Teardown in order (project container -> project image only)
docker stop blk-api                 # Stop running container (if started with -d)
docker rm blk-api                   # Remove container (or combine: docker rm -f blk-api)
docker rmi blk-hacking-ind-kiran-as # Remove local image
```

### Option 2: Run Prebuilt Image from Docker Hub (No Clone Required)

```bash
# 1. Pull latest verified image
docker pull kirankumaras/hackathon-docker:latest

# 2. Run automated tests
docker run --rm kirankumaras/hackathon-docker:latest pytest -v test/

# 3a. Start API in foreground (stops & auto-removes container on Ctrl+C)
docker run --rm --name hackathon-api -p 5477:5477 kirankumaras/hackathon-docker:latest

# 3b. Or start API in background (detached — Ctrl+C does NOT stop it)
docker run -d --name hackathon-api -p 5477:5477 kirankumaras/hackathon-docker:latest
docker logs -f hackathon-api        # Ctrl+C only exits log view

# 4. Teardown in order (project container -> project image only)
docker stop hackathon-api                        # Stop running container (if started with -d)
docker rm hackathon-api                          # Remove container (or combine: docker rm -f hackathon-api)
docker rmi kirankumaras/hackathon-docker:latest  # Remove downloaded image
```

### Option 3: Docker Compose (Development with Hot Reload — Requires Clone)

```bash
# From the cloned repository directory:
docker compose up --build

# Stop and remove Compose containers/networks
docker compose down
```

### Option 4: Local Python Environment (Without Docker — Requires Clone)

```bash
# Create and activate virtual environment (optional)
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate

# Install dependencies and start server
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 5477
```

Once running, the API is available at:
- **Base URL**: `http://localhost:5477`
- **Interactive Swagger UI**: `http://localhost:5477/docs`

---

## API Endpoints & Sample Requests

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/blackrock/challenge/v1/transactions:parse` | Enrich raw expenses with `ceiling` and `remanent` |
| `POST` | `/blackrock/challenge/v1/transactions:validator` | Validate transactions against negative amounts, limits, duplicates, and wage cap |
| `POST` | `/blackrock/challenge/v1/transactions:filter` | Validate and filter transactions using `q`, `p`, and `k` temporal rules |
| `POST` | `/blackrock/challenge/v1/returns:nps` | Compute inflation-adjusted NPS returns (7.11% p.a.) and tax benefit |
| `POST` | `/blackrock/challenge/v1/returns:index` | Compute inflation-adjusted NIFTY 50 Index returns (14.49% p.a.) |
| `GET` | `/blackrock/challenge/v1/performance` | Report uptime (`HH:mm:ss.SSS`), memory usage (`MB`), and active thread count |

### Sample Payloads (Insomnia / Postman / Swagger)

#### 1. `POST /blackrock/challenge/v1/transactions:parse`
```json
[
  {"date": "2023-10-12 20:15:30", "amount": 250},
  {"date": "2023-02-28 15:49:20", "amount": 375},
  {"date": "2023-07-01 21:59:00", "amount": 620},
  {"date": "2023-12-17 08:09:45", "amount": 480}
]
```

#### 2. `POST /blackrock/challenge/v1/transactions:validator`
```json
{
  "wage": 50000,
  "transactions": [
    {"date": "2023-01-15 10:30:00", "amount": 2000, "ceiling": 300, "remanent": 50},
    {"date": "2023-03-20 14:45:00", "amount": 3500, "ceiling": 400, "remanent": 70},
    {"date": "2023-06-10 09:15:00", "amount": 1500, "ceiling": 200, "remanent": 30},
    {"date": "2023-07-10 09:15:00", "amount": -250, "ceiling": 200, "remanent": 30}
  ]
}
```

#### 3. `POST /blackrock/challenge/v1/transactions:filter`
```json
{
  "q": [{"fixed": 0, "start": "2023-07-01 00:00:00", "end": "2023-07-31 23:59:59"}],
  "p": [{"extra": 30, "start": "2023-10-01 00:00:00", "end": "2023-12-31 23:59:59"}],
  "k": [{"start": "2023-01-01 00:00:00", "end": "2023-12-31 23:59:59"}],
  "wage": 50000,
  "transactions": [
    {"date": "2023-02-28 15:49:20", "amount": 375},
    {"date": "2023-07-15 10:30:00", "amount": 620},
    {"date": "2023-10-12 20:15:30", "amount": 250},
    {"date": "2023-10-12 20:15:30", "amount": 250},
    {"date": "2023-12-17 08:09:45", "amount": -480}
  ]
}
```

#### 4 & 5. `POST /blackrock/challenge/v1/returns:nps` and `POST /blackrock/challenge/v1/returns:index`
```json
{
  "age": 29,
  "wage": 50000,
  "inflation": 5.5,
  "q": [{"fixed": 0, "start": "2023-07-01 00:00:00", "end": "2023-07-31 23:59:59"}],
  "p": [{"extra": 25, "start": "2023-10-01 08:00:00", "end": "2023-12-31 19:59:59"}],
  "k": [
    {"start": "2023-01-01 00:00:00", "end": "2023-12-31 23:59:59"},
    {"start": "2023-03-01 00:00:00", "end": "2023-11-30 23:59:59"}
  ],
  "transactions": [
    {"date": "2023-02-28 15:49:20", "amount": 375},
    {"date": "2023-07-01 21:59:00", "amount": 620},
    {"date": "2023-10-12 20:15:30", "amount": 250},
    {"date": "2023-12-17 08:09:45", "amount": 480},
    {"date": "2023-12-17 08:09:45", "amount": -10}
  ]
}
```

#### 6. `GET /blackrock/challenge/v1/performance`
No request body required.

---

## Running Tests

### Inside Docker (Recommended)

```bash
# Run full test suite
docker run --rm blk-hacking-ind-kiran-as pytest -v test/

# Or using the Docker Hub image
docker run --rm kirankumaras/hackathon-docker:latest pytest -v test/
```

### Locally (Without Docker)

```bash
pip install pytest httpx
pytest -v test/

# Run individual suites
pytest -v test/test_validator.py
pytest -v test/test_filter.py
pytest -v test/test_returns.py
```

---

## Stopping & Cleaning Up Docker

### Project-Only Cleanup (Safe — Does Not Affect Other Projects)

```bash
# 1. Check running or exited containers
docker ps -a

# 2. Stop and remove this project's container(s)
docker stop hackathon-api        # or blk-api / <container-id>
docker rm hackathon-api          # (or combine: docker rm -f hackathon-api)

# 3. Remove this project's image(s)
docker rmi kirankumaras/hackathon-docker:latest
# docker rmi blk-hacking-ind-kiran-as:latest

# 4. (Optional) Remove only this project's specific build record from Docker Desktop
docker buildx history ls
docker buildx history rm <build-id>
```

### Optional: Global Build Cache Cleanup

> **Warning:** The commands below clear build cache and build history across **all** Docker projects on your machine (existing tagged images from other projects are kept, but their next builds will not reuse cached layers).

```bash
docker builder prune --all --force
docker buildx history rm --all
```

---

## CI/CD Pipeline

[.github/workflows/docker-push.yml](.github/workflows/docker-push.yml) runs automatically on pushes to `main`:
1. Builds the Docker image once from `Dockerfile`.
2. Runs the full `pytest -v test/` suite inside the built image.
3. Logs into Docker Hub and pushes `kirankumaras/hackathon-docker:latest` only if all tests pass.
