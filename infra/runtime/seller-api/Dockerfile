# PRODUCTION seller-api image (Plan 45 D3). Real entrypoint, non-root.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY packages/shared-python/src /app/packages/shared-python/src
COPY packages/sim-data/src /app/packages/sim-data/src
COPY apps/seller-api/src/seller_api /app/apps/seller-api/src/seller_api
COPY infra/runtime/seller-api/app.py /app/infra/runtime/seller-api/app.py

RUN pip install --no-cache-dir \
    "fastapi==0.167.0" \
    "uvicorn==0.56.0" \
    "x402[fastapi]==2.31.0" \
    "pydantic==2.14.4" \
    "boto3==1.44.23" \
    "cdp-sdk==1.54.1" \
    "mangum==0.22.0"

RUN groupadd --system app && useradd --system --uid 10001 --gid app --home-dir /app app \
    && chown -R app:app /app
USER app
ENV HOME=/app PYTHONPATH=/app/packages/shared-python/src:/app/packages/sim-data/src:/app/apps/seller-api/src:/app/infra/runtime/seller-api

EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
