# docker build -t blk-hacking-ind-kiran-as .

# OS selection criteria: python:3.11-slim (Debian Bookworm Linux) is chosen for its
# small image footprint, active security maintenance, and glibc/manylinux compatibility
# enabling fast prebuilt binary wheels for pydantic, uvicorn, and psutil without build tools.
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install test dependencies for running the test suite inside the container
RUN pip install --no-cache-dir pytest httpx

COPY . .

EXPOSE 5477

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5477"]
