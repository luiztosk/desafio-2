# Lambda handler smoke (Plan 52 D7): feeds minimal payload-format-2.0
# events to the Mangum handler inside the built images and asserts the
# load-bearing status/header shapes. Named handler_smoke.py (never
# test_*.py) so root pytest never collects it; mounted read-only into
# the container, never COPYed into the production images.
import sys


def _event(method: str, path: str, headers: dict | None = None,
           body: str = "") -> dict:
    return {
        "version": "2.0",
        "routeKey": f"{method} {path}",
        "rawPath": path,
        "rawQueryString": "",
        "headers": headers or {},
        "requestContext": {
            "accountId": "123456789012",
            "apiId": "smoke",
            "domainName": "smoke.invalid",
            "domainPrefix": "smoke",
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "handler_smoke",
            },
            "requestId": "smoke-request",
            "routeKey": f"{method} {path}",
            "stage": "$default",
            "time": "12/Dec/2026:00:00:00 +0000",
            "timeEpoch": 0,
        },
        "body": body,
        "isBase64Encoded": False,
    }


def _check(failures: list, label: str, condition: bool, detail: str) -> None:
    print(f"{'ok' if condition else 'FAIL'}: {label} ({detail})")
    if not condition:
        failures.append(label)


def _seller(failures: list) -> None:
    from app import handler

    offers = handler(_event("GET", "/offers"), {})
    _check(failures, "seller GET /offers -> 200",
           offers.get("statusCode") == 200, f"got {offers.get('statusCode')}")
    _check(failures, "seller GET /offers body lists coupons route",
           "/agregador/cupons" in (offers.get("body") or ""),
           "body must contain /agregador/cupons")

    paid = handler(_event("GET", "/agregador/cupons"), {})
    _check(failures, "seller unsigned GET /agregador/cupons -> 402",
           paid.get("statusCode") == 402, f"got {paid.get('statusCode')}")
    header_names = {k.lower() for k in (paid.get("headers") or {})}
    _check(failures, "seller 402 carries PAYMENT-REQUIRED header",
           "payment-required" in header_names,
           f"headers={sorted(header_names)}")


def _buyer(failures: list) -> None:
    from app import handler

    body = '{"message": "hello"}'
    no_auth = handler(_event("POST", "/chat",
                             {"content-type": "application/json"}, body), {})
    _check(failures, "buyer POST /chat no Bearer -> 401",
           no_auth.get("statusCode") == 401,
           f"got {no_auth.get('statusCode')}")

    garbage = handler(_event(
        "POST", "/chat",
        {"content-type": "application/json",
         "authorization": "Bearer garbage"}, body), {})
    _check(failures, "buyer POST /chat garbage Bearer -> 401",
           garbage.get("statusCode") == 401,
           f"got {garbage.get('statusCode')}")

    wrong_method = handler(_event("GET", "/chat"), {})
    _check(failures, "buyer GET /chat -> 405",
           wrong_method.get("statusCode") == 405,
           f"got {wrong_method.get('statusCode')}")


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("seller", "buyer"):
        print("usage: handler_smoke.py seller|buyer")
        return 2
    failures: list = []
    if sys.argv[1] == "seller":
        _seller(failures)
    else:
        _buyer(failures)
    if failures:
        print(f"handler smoke FAILED: {failures}")
        return 1
    print(f"handler smoke ({sys.argv[1]}): PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
