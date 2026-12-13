# LAMBDA seller-api image (Plan 52 §9). The Lambda base carries the
# Runtime Interface Client and its entrypoint consumes exactly one CMD
# argument: the handler. The Fargate image (python:3.13-slim + uvicorn
# CMD) has no RIC, so Lambda rejects it at init
# (Runtime.InvalidEntrypoint, live 2026-12-13). Source closure and pip
# pins mirror infra/runtime/seller-api/Dockerfile (Plan 45 D3) under
# /var/task (the Lambda task root), except uvicorn, dropped: Lambda
# invokes the handler in-process via the RIC — no HTTP server process
# exists to run it, and no app code imports it. Non-root uid 10001
# retained from the Fargate posture as a numeric USER: the Lambda base
# ships no shadow-utils (no useradd/groupadd), and installing it just
# for a name is distro churn — the RIC and Python never resolve the
# username (HOME is set explicitly). /tmp is mode 1777 in the base, so
# the unprivileged RIC starts cleanly (RIE-proven, Plan 52 §9).
FROM public.ecr.aws/lambda/python:3.13@sha256:d36f671f53febfe40de813fd07a541df16961b3893b2f44cf09f4e623e188539

COPY packages/shared-python/src /var/task/packages/shared-python/src
COPY packages/sim-data/src /var/task/packages/sim-data/src
COPY apps/seller-api/src/seller_api /var/task/apps/seller-api/src/seller_api
COPY infra/runtime/seller-api/app.py /var/task/app.py

RUN pip install --no-cache-dir \
    "fastapi==0.167.0" \
    "x402[fastapi]==2.31.0" \
    "pydantic==2.14.4" \
    "boto3==1.44.23" \
    "cdp-sdk==1.54.1" \
    "mangum==0.22.0"

RUN chown -R 10001:10001 /var/task
USER 10001:10001
ENV PYTHONUNBUFFERED=1 HOME=/var/task PYTHONPATH=/var/task/packages/shared-python/src:/var/task/packages/sim-data/src:/var/task/apps/seller-api/src

CMD ["app.handler"]
