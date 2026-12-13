"""Offline tests for scripts/bootstrap_admin.py (Plan 55 §D4).

The script is loaded by path (importlib, smoke-test precedent) and
driven through a recording fake boto3-style Cognito client. No live
Cognito call is ever made; every fail-closed path must mutate nothing,
and no create call may ever carry ``Password=`` or ``MessageAction``.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent / "scripts" / "bootstrap_admin.py"
)
POOL_ID = "pool-from-env"
EMAIL = "root@example.com"
MUTATING = {"admin_create_user", "admin_add_user_to_group", "admin_reset_user_password"}


def _load_module():
    if not SCRIPT_PATH.exists():
        pytest.skip(
            "bootstrap script missing outside the normal tree "
            "(mutation sandbox copy; script outside mutation scope)"
        )
    spec = importlib.util.spec_from_file_location(
        "bootstrap_admin_under_test", SCRIPT_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bootstrap():
    return _load_module()


class FakeCognitoError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeClient:
    """Recording boto3-style cognito-idp double."""

    def __init__(self, groups=("Admins",), existing=False, pages=None):
        self.groups = list(groups)
        self.existing = existing
        # Optional list_groups pagination: [(group names, next token), ...].
        self.pages = list(pages) if pages else None
        self._served_pages: set[int] = set()
        self.calls: list[tuple[str, dict]] = []

    def _record(self, name, kwargs):
        self.calls.append((name, dict(kwargs)))

    def names(self):
        return [name for name, _ in self.calls]

    def mutating_calls(self):
        return [(n, k) for n, k in self.calls if n in MUTATING]

    def kwargs_of(self, name):
        return [k for n, k in self.calls if n == name]

    def _page_index_after(self, token):
        tokens = [next_token for _, next_token in self.pages]
        return tokens.index(token) + 1

    def list_groups(self, **kwargs):
        self._record("list_groups", kwargs)
        if self.pages is None:
            return {"Groups": [{"GroupName": g} for g in self.groups]}
        token = kwargs.get("NextToken")
        index = 0 if token is None else self._page_index_after(token)
        if index in self._served_pages:
            raise AssertionError(
                f"list_groups pagination repeated page {index} (token={token!r})"
            )
        self._served_pages.add(index)
        groups, next_token = self.pages[index]
        response = {"Groups": [{"GroupName": g} for g in groups]}
        if next_token:
            response["NextToken"] = next_token
        return response

    def admin_get_user(self, **kwargs):
        self._record("admin_get_user", kwargs)
        if not self.existing:
            raise FakeCognitoError("UserNotFoundException")
        return {"Username": kwargs["Username"]}

    def admin_create_user(self, **kwargs):
        self._record("admin_create_user", kwargs)
        if self.existing:
            raise FakeCognitoError("UsernameExistsException")
        return {"User": {"Username": kwargs["Username"]}}

    def admin_add_user_to_group(self, **kwargs):
        self._record("admin_add_user_to_group", kwargs)
        return {}

    def admin_reset_user_password(self, **kwargs):
        self._record("admin_reset_user_password", kwargs)
        return {}


def run_main(bootstrap, fake, argv, environ, outputs_paths=(), lines=None):
    lines = lines if lines is not None else []

    def factory(region=None):
        factory.regions.append(region)
        return fake

    factory.regions = []
    code = bootstrap.main(
        argv,
        client_factory=factory,
        environ=environ,
        outputs_paths=outputs_paths,
        out=lines.append,
    )
    return code, lines, factory


def env(**overrides):
    base = {
        "FIRST_ADMIN_EMAIL": EMAIL,
        "COGNITO_USER_POOL_ID": POOL_ID,
        "AWS_REGION": "eu-west-1",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Fail-closed resolution: email, pool, group - nothing mutates
# ---------------------------------------------------------------------------
def test_missing_first_admin_email_fails_closed(bootstrap, capsys):
    fake = FakeClient()
    code, lines, factory = run_main(bootstrap, fake, [], {})
    assert code == 1
    assert "FIRST_ADMIN_EMAIL" in capsys.readouterr().err
    assert factory.regions == []
    assert fake.calls == []
    assert lines == []


@pytest.mark.parametrize("value", ["", "   ", "not-an-email", "a@b", "a@@b.com", "@x.com"])
def test_invalid_first_admin_email_fails_closed(bootstrap, capsys, value):
    fake = FakeClient()
    code, _, factory = run_main(
        bootstrap, fake, [], env(FIRST_ADMIN_EMAIL=value)
    )
    assert code == 1
    assert factory.regions == []
    assert fake.calls == []


def test_missing_pool_fails_closed(bootstrap, capsys):
    fake = FakeClient()
    code, _, factory = run_main(
        bootstrap, fake, [], {"FIRST_ADMIN_EMAIL": EMAIL}, outputs_paths=()
    )
    assert code == 1
    assert "user pool" in capsys.readouterr().err.lower()
    assert factory.regions == []
    assert fake.calls == []


def test_missing_admins_group_fails_closed_no_mutation(bootstrap, capsys):
    fake = FakeClient(groups=())
    code, _, _ = run_main(bootstrap, fake, [], env())
    assert code == 1
    assert "Admins group not found" in capsys.readouterr().err
    assert fake.names() == ["list_groups"]
    assert fake.mutating_calls() == []


def test_group_search_paginates_until_admins_found(bootstrap):
    fake = FakeClient(
        pages=[(("Operators",), "page-2"), (("Admins",), None)]
    )
    code, _, _ = run_main(bootstrap, fake, ["--dry-run"], env())
    assert code == 0
    assert fake.kwargs_of("list_groups") == [
        {"UserPoolId": POOL_ID},
        {"UserPoolId": POOL_ID, "NextToken": "page-2"},
    ]


def test_group_search_pagination_exhausted_fails_closed(bootstrap, capsys):
    fake = FakeClient(
        pages=[(("Operators",), "page-2"), (("Viewers",), None)]
    )
    code, _, _ = run_main(bootstrap, fake, ["--dry-run"], env())
    assert code == 1
    assert "Admins group not found" in capsys.readouterr().err
    assert fake.names() == ["list_groups", "list_groups"]
    assert fake.mutating_calls() == []


# ---------------------------------------------------------------------------
# Pool resolution order: flag > env > cdk-outputs.json
# ---------------------------------------------------------------------------
def test_pool_from_env_used_and_region_passed(bootstrap):
    fake = FakeClient(existing=False)
    code, _, factory = run_main(bootstrap, fake, ["--dry-run"], env())
    assert code == 0
    assert factory.regions == ["eu-west-1"]
    assert fake.kwargs_of("list_groups")[0]["UserPoolId"] == POOL_ID


def test_cli_pool_flag_wins_over_env(bootstrap):
    fake = FakeClient(existing=False)
    code, _, _ = run_main(bootstrap, fake, ["--dry-run", "--user-pool-id", "pool-cli"], env())
    assert code == 0
    assert fake.kwargs_of("list_groups")[0]["UserPoolId"] == "pool-cli"


def test_pool_from_cdk_outputs_file(bootstrap, tmp_path):
    outputs = tmp_path / "cdk-outputs.json"
    outputs.write_text(
        json.dumps({"CognitoStack": {"UserPoolId": "pool-from-file"}})
    )
    fake = FakeClient(existing=False)
    code, _, _ = run_main(
        bootstrap,
        fake,
        ["--dry-run"],
        {"FIRST_ADMIN_EMAIL": EMAIL, "AWS_REGION": "eu-west-1"},
        outputs_paths=(outputs,),
    )
    assert code == 0
    assert fake.kwargs_of("list_groups")[0]["UserPoolId"] == "pool-from-file"


# ---------------------------------------------------------------------------
# Dry-run: read-only, prints the intended branch, mutates nothing
# ---------------------------------------------------------------------------
def test_dry_run_create_intent_mutates_nothing(bootstrap):
    fake = FakeClient(existing=False)
    code, lines, _ = run_main(bootstrap, fake, ["--dry-run"], env())
    assert code == 0
    assert lines and "would create" in lines[0] and EMAIL in lines[0]
    assert fake.names() == ["list_groups", "admin_get_user"]
    assert fake.mutating_calls() == []


def test_dry_run_existing_intent_mutates_nothing(bootstrap):
    fake = FakeClient(existing=True)
    code, lines, _ = run_main(bootstrap, fake, ["--dry-run"], env())
    assert code == 0
    assert "would assert" in lines[0] and "reset" in lines[0]
    assert fake.mutating_calls() == []


# ---------------------------------------------------------------------------
# Real runs: create path and exists/resend path; never Password/MessageAction
# ---------------------------------------------------------------------------
def test_real_create_path_calls(bootstrap):
    fake = FakeClient(existing=False)
    code, lines, _ = run_main(bootstrap, fake, [], env())
    assert code == 0
    assert fake.names() == [
        "list_groups",
        "admin_create_user",
        "admin_add_user_to_group",
    ]
    create = fake.kwargs_of("admin_create_user")[0]
    assert "Password" not in create
    assert "MessageAction" not in create
    assert create["UserPoolId"] == POOL_ID
    assert create["Username"] == EMAIL
    assert create["DesiredDeliveryMediums"] == ["EMAIL"]
    assert create["UserAttributes"] == [
        {"Name": "email", "Value": EMAIL},
        {"Name": "email_verified", "Value": "true"},
    ]
    group = fake.kwargs_of("admin_add_user_to_group")[0]
    assert group == {
        "UserPoolId": POOL_ID,
        "Username": EMAIL,
        "GroupName": "Admins",
    }
    assert lines and EMAIL in lines[0]


def test_real_exists_path_get_group_reset_order(bootstrap):
    fake = FakeClient(existing=True)
    code, lines, _ = run_main(bootstrap, fake, [], env())
    assert code == 0
    assert fake.names() == [
        "list_groups",
        "admin_create_user",
        "admin_get_user",
        "admin_add_user_to_group",
        "admin_reset_user_password",
    ]
    for _, kwargs in fake.mutating_calls():
        assert "Password" not in kwargs
        assert "MessageAction" not in kwargs
    assert fake.kwargs_of("admin_reset_user_password")[0] == {
        "UserPoolId": POOL_ID,
        "Username": EMAIL,
    }
    assert lines and "resent" in lines[0]


def test_module_import_never_imports_boto3():
    if not SCRIPT_PATH.exists():
        pytest.skip(
            "bootstrap script missing outside the normal tree "
            "(mutation sandbox copy; script outside mutation scope)"
        )
    code = (
        "import importlib.util, sys;"
        f"s=importlib.util.spec_from_file_location('b','{SCRIPT_PATH}');"
        "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
        "assert 'boto3' not in sys.modules, 'boto3 leaked at import'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
