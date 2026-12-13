"""Offline contract test: Cognito method names vs the real boto3 service model.

Regression (post-deploy): ``scripts/bootstrap_admin.py`` called
``client.admin_list_groups(...)``, which is not a real cognito-idp
operation (the real method is ``list_groups``), so the bootstrap
crashed on first use while its fake kept the suite green. This test
extracts the Cognito method names actually used by both the bootstrap
script and the production runtime (``infra/runtime/buyer-api/app.py``
via its ``_call("...", ...)`` seam) and checks each against the real
boto3/botocore cognito-idp service model. No method is ever invoked
and no network or credentials are needed (dummy credentials only).
"""

import ast
from pathlib import Path

import boto3
import botocore.session
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BOOTSTRAP_PATH = REPO_ROOT / "scripts" / "bootstrap_admin.py"
RUNTIME_PATH = REPO_ROOT / "infra" / "runtime" / "buyer-api" / "app.py"

EXPECTED_BOOTSTRAP_METHODS = {
    "list_groups",
    "admin_create_user",
    "admin_get_user",
    "admin_add_user_to_group",
    "admin_reset_user_password",
}
EXPECTED_RUNTIME_METHODS = {
    "admin_create_user",
    "admin_reset_user_password",
    "admin_add_user_to_group",
}
# Parameter names used at the call sites (direct kwargs in
# bootstrap_admin.py and in the runtime _call(...) invocations), plus
# the dict keys inserted for the **kwargs-packed list_groups call in
# group_exists (UserPoolId, NextToken) and the _create_user_kwargs
# dict packed into admin_create_user. The extraction tests below
# assert the call sites still pass exactly these names, and the
# shape test asserts each name exists on the real service model.
EXPECTED_PARAMS = {
    "list_groups": {"UserPoolId", "NextToken"},
    "admin_create_user": {
        "UserPoolId",
        "Username",
        "UserAttributes",
        "DesiredDeliveryMediums",
    },
    "admin_get_user": {"UserPoolId", "Username"},
    "admin_add_user_to_group": {"UserPoolId", "Username", "GroupName"},
    "admin_reset_user_password": {"UserPoolId", "Username"},
}


def _require_sources():
    missing = [
        path
        for path in (BOOTSTRAP_PATH, RUNTIME_PATH)
        if not path.exists()
    ]
    if not missing:
        return
    if "mutants" in REPO_ROOT.parts:
        pytest.skip(
            "source files missing outside the normal tree "
            "(mutation sandbox copy; sources outside mutation scope)"
        )
    raise AssertionError(
        f"source files missing in the normal tree: {[str(p) for p in missing]}"
    )


def _parse(path: Path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def bootstrap_client_methods() -> set[str]:
    """Method names called as ``client.<name>(...)`` in bootstrap_admin.py."""
    _require_sources()
    names = set()
    for node in ast.walk(_parse(BOOTSTRAP_PATH)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "client"
        ):
            names.add(func.attr)
    return names


def _is_call_seam(func) -> bool:
    """True for a ``_call`` reference, as attribute (``self._call``) or name."""
    return (
        isinstance(func, ast.Attribute) and func.attr == "_call"
    ) or (isinstance(func, ast.Name) and func.id == "_call")


def runtime_call_methods() -> set[str]:
    """First-arg string names passed to ``_call("...", ...)`` in the runtime."""
    _require_sources()
    names = set()
    for node in ast.walk(_parse(RUNTIME_PATH)):
        if not isinstance(node, ast.Call):
            continue
        if not _is_call_seam(node.func) or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            names.add(first.value)
    return names


def _dict_keys(node) -> set[str]:
    return {
        key.value
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }


def _is_subscript_key(target) -> bool:
    return (
        isinstance(target, ast.Subscript)
        and isinstance(target.value, ast.Name)
        and isinstance(target.slice, ast.Constant)
        and isinstance(target.slice.value, str)
    )


def _record_assignment(keys, target, value):
    if isinstance(target, ast.Name) and isinstance(value, ast.Dict):
        keys.setdefault(target.id, set()).update(_dict_keys(value))
    elif _is_subscript_key(target):
        keys.setdefault(target.value.id, set()).add(target.slice.value)


def _assigned_param_keys(tree) -> dict[str, set[str]]:
    """Variable name -> dict keys assigned to it (``d = {...}``/``d[k] =``)."""
    keys: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                _record_assignment(keys, target, node.value)
    return keys


def _returned_dict_keys(tree) -> dict[str, set[str]]:
    """Function name -> keys of dict literals it returns."""
    helpers: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        found = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Dict):
                found.update(_dict_keys(sub.value))
        if found:
            helpers[node.name] = found
    return helpers


def _unpack_keys(value, var_keys, helper_keys) -> set[str]:
    """Param names packed via ``**value`` at a call site."""
    if isinstance(value, ast.Name):
        return set(var_keys.get(value.id, set()))
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
        return set(helper_keys.get(value.func.id, set()))
    if isinstance(value, ast.Dict):
        return _dict_keys(value)
    return set()


def _accumulate_kwargs(found, keywords, var_keys, helper_keys):
    for keyword in keywords:
        if keyword.arg is None:
            found.update(_unpack_keys(keyword.value, var_keys, helper_keys))
        else:
            found.add(keyword.arg)


def _is_client_call(node) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "client"
    )


def bootstrap_client_params() -> dict[str, set[str]]:
    """Actual parameter names passed to each ``client.<method>(...)`` call."""
    _require_sources()
    tree = _parse(BOOTSTRAP_PATH)
    var_keys = _assigned_param_keys(tree)
    helper_keys = _returned_dict_keys(tree)
    params: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if _is_client_call(node):
            _accumulate_kwargs(
                params.setdefault(node.func.attr, set()),
                node.keywords,
                var_keys,
                helper_keys,
            )
    return params


def _runtime_method_name(node):
    if not isinstance(node, ast.Call) or not _is_call_seam(node.func):
        return None
    if not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def runtime_call_params() -> dict[str, set[str]]:
    """Actual parameter names passed to each runtime ``_call("...", ...)``."""
    _require_sources()
    tree = _parse(RUNTIME_PATH)
    var_keys = _assigned_param_keys(tree)
    helper_keys = _returned_dict_keys(tree)
    params: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        name = _runtime_method_name(node)
        if name is not None:
            _accumulate_kwargs(
                params.setdefault(name, set()), node.keywords, var_keys, helper_keys
            )
    return params


def _to_pascal(snake_name: str) -> str:
    return "".join(
        part[:1].upper() + part[1:] for part in snake_name.split("_") if part
    )


@pytest.fixture(scope="module")
def service_model():
    return botocore.session.Session().get_service_model("cognito-idp")


@pytest.fixture(scope="module")
def cognito_client():
    # Dummy credentials + region: construction only, never invoked,
    # so this stays fully offline (no metadata lookup, no network).
    return boto3.client(
        "cognito-idp",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def _input_members(service_model, snake_name: str) -> set[str]:
    operation = service_model.operation_model(_to_pascal(snake_name))
    shape = operation.input_shape
    return set(shape.members) if shape is not None else set()


def test_bootstrap_extraction_finds_expected_methods():
    methods = bootstrap_client_methods()
    assert methods, "no client.<method>(...) calls extracted from bootstrap_admin.py"
    assert EXPECTED_BOOTSTRAP_METHODS <= methods


def test_runtime_extraction_finds_expected_methods():
    methods = runtime_call_methods()
    assert methods, 'no _call("...", ...) names extracted from runtime app.py'
    assert EXPECTED_RUNTIME_METHODS <= methods


def test_admin_list_groups_not_used_anywhere():
    union = bootstrap_client_methods() | runtime_call_methods()
    assert union, "extraction unexpectedly empty (vacuous test)"
    assert "admin_list_groups" not in union


def test_every_extracted_method_exists_on_real_cognito_client(
    service_model, cognito_client
):
    union = bootstrap_client_methods() | runtime_call_methods()
    assert union, "extraction unexpectedly empty (vacuous test)"
    for name in sorted(union):
        assert hasattr(cognito_client, name), (
            f"{name!r} is not a method of the real boto3 cognito-idp client"
        )
        assert _to_pascal(name) in service_model.operation_names, (
            f"{name!r} ({_to_pascal(name)!r}) is not a cognito-idp operation"
        )


def test_parameter_shapes_cover_call_site_kwargs(service_model):
    union = bootstrap_client_methods() | runtime_call_methods()
    assert union, "extraction unexpectedly empty (vacuous test)"
    for name in sorted(union):
        required = EXPECTED_PARAMS[name]
        members = _input_members(service_model, name)
        assert required <= members, (
            f"{name}: call-site params {sorted(required - members)} "
            f"missing from input shape members {sorted(members)}"
        )


def test_call_site_params_match_expected_shapes():
    extracted = bootstrap_client_params()
    for name, params in runtime_call_params().items():
        extracted[name] = extracted.get(name, set()) | params
    assert extracted, "extraction unexpectedly empty (vacuous test)"
    assert extracted == EXPECTED_PARAMS
