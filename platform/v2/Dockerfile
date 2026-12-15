FROM python:3.12-slim

WORKDIR /app

# System deps needed by some device plugins and ML libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps
COPY v2/requirements.txt /app/v2/requirements.txt
RUN pip install --no-cache-dir -r /app/v2/requirements.txt

# Copy everything the app needs
COPY backend/     /app/backend/
COPY models/      /app/models/
COPY site/        /app/site/
COPY v2/          /app/v2/

ENV PYTHONPATH=/app
WORKDIR /app

CMD ["uvicorn", "v2.gateway.app:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "2"]
