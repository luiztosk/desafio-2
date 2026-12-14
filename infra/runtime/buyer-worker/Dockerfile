# LAMBDA buyer worker image (Plan 63 S2). Variant of
# infra/runtime/buyer-lambda/Dockerfile: same pinned base, same COPY
# closure and pip pins, but the worker stub app.py replaces the API
# app.py, so CMD is app.worker_handler. The stub does not import
# buyer_api at top level (signer reads env at import, Plan 52 D4);
# S3's buyer_api.worker.handler owns the secrets-loader ordering.
FROM public.ecr.aws/lambda/python:3.13@sha256:d36f671f53febfe40de813fd07a541df16961b3893b2f44cf09f4e623e188539

COPY packages/shared-python/src /var/task/packages/shared-python/src
COPY apps/buyer-api/src/buyer_api /var/task/apps/buyer-api/src/buyer_api
COPY infra/runtime/buyer-worker/app.py /var/task/app.py

RUN pip install --no-cache-dir \
    "fastapi==0.167.0" \
    "strands-agents==1.69.0" \
    "boto3==1.44.23" \
    "x402[evm]==2.31.0" \
    "httpx==0.29.0" \
    "pydantic==2.14.4" \
    "PyJWT[crypto]==2.15.1" \
    "cryptography==51.0.1" \
    "mangum==0.22.0"

RUN chown -R 10001:10001 /var/task
USER 10001:10001
ENV PYTHONUNBUFFERED=1 HOME=/var/task PYTHONPATH=/var/task/packages/shared-python/src:/var/task/apps/buyer-api/src

CMD ["app.worker_handler"]
