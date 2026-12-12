# LOCAL-ONLY composition shim (Plan 36 D4). Never used in
# production/AWS: accepts any Bearer token and never calls an LLM.
import os
from decimal import Decimal

import boto3

from buyer_api.main import create_app
from buyer_api.turn_runner import TurnOutcome


def local_verify_fn(token: str) -> dict:
    """verify_fn contract (auth.py:35): token -> claims with sub.
    Mirrors tests/test_chat.py:52-55 fake_verify's contract; locally ANY
    non-empty token maps to the fixed local subject. Missing Bearer is
    still rejected 401 by CognitoAuthorizer before this is called."""
    if not token.strip():
        raise ValueError("invalid token")
    return {"sub": "local-user"}


class LocalDeterministicRunner:
    """Mirrors SpyRunner/CapturingRunner (test_chat.py:82-103):
    one canned outcome, no LLM, no tools, no payment, no commits."""

    def run(self, request):
        return TurnOutcome(text="local smoke: deterministic turn complete")


class LocalDynamoClientAdapter:
    """Dialect adapter for the landed DynamoLedger (LOCAL-ONLY shim fix).

    DynamoLedger speaks plain values (str keys, Decimal values, dict
    reads); a real boto3 ``client`` speaks AttributeValue dicts
    (``{"S": ...}`` / ``{"N": ...}``) on the wire and in responses.
    This adapter wraps the real client and translates both ways so
    the env-resolved DynamoLedger works against DynamoDB Local with
    no ``apps/**``/``packages/**`` edit. The proper fix belongs in
    ``packages/shared-python`` (later slice); this shim only exists
    under ``infra/local/`` for the local stack.
    """

    def __init__(self, client=None):
        if client is None:
            client = boto3.client(
                "dynamodb",
                region_name=os.getenv("AWS_REGION") or None,
                endpoint_url=os.getenv("DYNAMODB_ENDPOINT_URL") or None,
            )
        self._client = client

    @classmethod
    def _to_wire(cls, value):
        if isinstance(value, bool):
            return {"BOOL": value}
        if isinstance(value, str):
            return {"S": value}
        if isinstance(value, (Decimal, int, float)):
            return {"N": str(value)}
        if isinstance(value, dict):
            return {"M": {k: cls._to_wire(v) for k, v in value.items()}}
        if isinstance(value, (list, tuple)):
            return {"L": [cls._to_wire(v) for v in value]}
        if value is None:
            return {"NULL": True}
        raise TypeError(f"unsupported DynamoDB value type: {type(value)!r}")

    @classmethod
    def _from_wire(cls, attribute_value):
        if "S" in attribute_value:
            return attribute_value["S"]
        if "N" in attribute_value:
            return Decimal(attribute_value["N"])
        if "BOOL" in attribute_value:
            return attribute_value["BOOL"]
        if "NULL" in attribute_value:
            return None
        if "M" in attribute_value:
            return {k: cls._from_wire(v) for k, v in attribute_value["M"].items()}
        if "L" in attribute_value:
            return [cls._from_wire(v) for v in attribute_value["L"]]
        raise TypeError(
            f"unsupported AttributeValue shape: {sorted(attribute_value)!r}"
        )

    @classmethod
    def _plain_item(cls, item):
        return {k: cls._from_wire(v) for k, v in item.items()}

    def get_item(self, *, TableName, Key, ConsistentRead):
        response = self._client.get_item(
            TableName=TableName,
            Key={k: self._to_wire(v) for k, v in Key.items()},
            ConsistentRead=ConsistentRead,
        )
        if "Item" in response:
            response = {**response, "Item": self._plain_item(response["Item"])}
        return response

    def update_item(
        self,
        *,
        TableName,
        Key,
        UpdateExpression,
        ConditionExpression=None,
        ExpressionAttributeNames=None,
        ExpressionAttributeValues=None,
        ReturnValues=None,
    ):
        kwargs = {
            "TableName": TableName,
            "Key": {k: self._to_wire(v) for k, v in Key.items()},
            "UpdateExpression": UpdateExpression,
        }
        if ConditionExpression is not None:
            kwargs["ConditionExpression"] = ConditionExpression
        if ExpressionAttributeNames is not None:
            kwargs["ExpressionAttributeNames"] = ExpressionAttributeNames
        if ExpressionAttributeValues is not None:
            kwargs["ExpressionAttributeValues"] = {
                k: self._to_wire(v) for k, v in ExpressionAttributeValues.items()
            }
        if ReturnValues is not None:
            kwargs["ReturnValues"] = ReturnValues
        response = self._client.update_item(**kwargs)
        if "Attributes" in response:
            response = {
                **response,
                "Attributes": self._plain_item(response["Attributes"]),
            }
        return response


app = create_app(
    verify_fn=local_verify_fn,
    turn_runner=LocalDeterministicRunner(),
    remaining_credits=1000,
    dynamo_client=LocalDynamoClientAdapter(),
)
