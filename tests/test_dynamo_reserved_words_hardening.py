"""Repo-scope guard: no bare DynamoDB reserved words in shipped expressions.

String-level only: this test parses shipped source with ``ast`` and
inspects the string constants that feed ``*Expression`` kwargs (plus
expression-looking constants assigned to locals such as ``condition``
or ``update_expression``). The fake tables used elsewhere cannot
validate reserved words -- real DynamoDB rejects a bare ``status``
attribute name. This guard plus the recorded-call alias pins in the
task-store suites are the closure; live DynamoDB remains the final
proof (the main coordinator re-probes post-deploy).
"""

import ast
import re
from pathlib import Path

EXPRESSION_KWARGS = {
    "UpdateExpression",
    "ConditionExpression",
    "KeyConditionExpression",
    "FilterExpression",
    "ProjectionExpression",
}

# DynamoDB reserved words that must never appear bare (whole-token,
# case-insensitive) in an expression. Compound names such as
# ``spent_usdc`` or ``version`` are not whole-token matches and pass.
RESERVED_WORDS = {
    "status",
    "name",
    "value",
    "count",
    "size",
    "date",
    "time",
    "timestamp",
    "year",
    "month",
    "day",
    "hour",
    "key",
    "index",
    "table",
    "user",
    "type",
    "data",
    "string",
    "number",
    "boolean",
    "list",
    "map",
    "set",
    "add",
    "delete",
    "in",
    "between",
    "all",
    "allow",
    "and",
    "any",
    "array",
    "as",
    "asc",
    "case",
    "collate",
    "column",
    "constraint",
    "create",
    "default",
    "desc",
    "distinct",
    "else",
    "end",
    "except",
    "false",
    "from",
    "function",
    "grant",
    "group",
    "having",
    "if",
    "insert",
    "instead",
    "intersect",
    "interval",
    "join",
    "limit",
    "local",
    "not",
    "null",
    "of",
    "on",
    "or",
    "order",
    "primary",
    "revoke",
    "select",
    "then",
    "to",
    "true",
    "union",
    "unique",
    "update",
    "when",
    "where",
    "window",
    "with",
}

DYNAMO_CALLS = {"put_item", "update_item", "get_item", "scan", "query"}

SCAN_ROOTS = (
    Path("apps") / "buyer-api" / "src",
    Path("apps") / "seller-api" / "src",
    Path("packages") / "shared-python" / "src",
)

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _repo_root() -> Path:
    """Walk up from this file until ``apps/buyer-api/src`` exists."""
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "apps" / "buyer-api" / "src").is_dir():
            return candidate
    raise AssertionError(
        "repo root not found: no ancestor of "
        f"{here} contains apps/buyer-api/src"
    )


def _string_values(node, var_map):
    """(lineno, text) string values under an expression node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [(node.lineno, node.value)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _string_values(node.left, var_map) + _string_values(
            node.right, var_map
        )
    if isinstance(node, ast.IfExp):
        return _string_values(node.body, var_map) + _string_values(
            node.orelse, var_map
        )
    if isinstance(node, ast.JoinedStr):
        parts = []
        for piece in node.values:
            if isinstance(piece, ast.Constant) and isinstance(piece.value, str):
                parts.append((piece.lineno, piece.value))
        return parts
    if isinstance(node, ast.Name):
        return list(var_map.get(node.id, []))
    if isinstance(node, (ast.Tuple, ast.List)):
        values = []
        for element in node.elts:
            values.extend(_string_values(element, var_map))
        return values
    return []


def _looks_like_expression(text: str) -> bool:
    upper = text.upper()
    lower = text.lower()
    return (
        upper.startswith(("SET ", "REMOVE "))
        or " REMOVE " in upper
        or "= :" in text
        or ">= :" in text
        or "<= :" in text
        or "attribute_not_exists(" in lower
        or "attribute_exists(" in lower
        or "if_not_exists(" in lower
        or "if_exists(" in lower
    )


def _collect_file_expressions(path: Path):
    """(relpath, [{'lineno': int, 'text': str}]) expressions in one file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    var_map = {}
    for node in ast.walk(tree):
        targets = []
        value = None
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            value = node.value
        for target in targets:
            if isinstance(target, ast.Name):
                var_map.setdefault(target.id, []).extend(
                    _string_values(value, var_map)
                )
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if attr in DYNAMO_CALLS:
                for keyword in node.keywords:
                    if keyword.arg in EXPRESSION_KWARGS:
                        for lineno, text in _string_values(keyword.value, var_map):
                            found[(lineno, text)] = text
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.slice, ast.Constant)
                    and target.slice.value in EXPRESSION_KWARGS
                ):
                    for lineno, text in _string_values(node.value, var_map):
                        found[(lineno, text)] = text
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _looks_like_expression(node.value)
        ):
            found[(node.lineno, node.value)] = node.value
    return [
        {"lineno": lineno, "text": text}
        for (lineno, text) in sorted(found)
    ]


def _bare_reserved_words(text: str):
    """Reserved words used bare in an expression string.

    Excludes ``#aliases`` (preceded by ``#``), ``:values`` (preceded
    by ``:``), function names immediately followed by ``(`` such as
    ``attribute_not_exists``/``if_not_exists``/``size``, and DynamoDB
    syntax keywords (``SET``/``REMOVE``/``AND``/``OR``/``NOT``/...) --
    the last are in the reserved set for safety, so syntax keywords
    used as bare tokens are skipped explicitly via a small allowlist.
    """
    syntax = {"set", "remove", "add", "delete", "and", "or", "not", "in", "between"}
    violations = []
    for match in _TOKEN_RE.finditer(text):
        token = match.group(0)
        lowered = token.lower()
        if lowered not in RESERVED_WORDS or lowered in syntax:
            continue
        start = match.start()
        if start > 0 and text[start - 1] in "#:":
            continue
        end = match.end()
        if end < len(text) and text[end] == "(":
            continue
        violations.append(token)
    return violations


def _all_expressions():
    root = _repo_root()
    collected = []
    for rel_root in SCAN_ROOTS:
        base = root / rel_root
        assert base.is_dir(), f"scan root missing: {base}"
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(root)
            for expr in _collect_file_expressions(path):
                collected.append((rel, expr["lineno"], expr["text"]))
    return collected


def test_no_bare_reserved_words_in_shipped_dynamo_expressions():
    expressions = _all_expressions()
    assert expressions, "guard collected no expressions (vacuous scan)"
    violations = []
    for rel, lineno, text in expressions:
        for word in _bare_reserved_words(text):
            violations.append(f"{rel}:{lineno}: bare reserved word {word!r} in {text!r}")
    assert violations == [], "bare reserved words in Dynamo expressions:\n" + "\n".join(
        violations
    )


def test_guard_finds_status_alias_expressions_in_tasks_py():
    expressions = _all_expressions()
    tasks_exprs = [
        text for rel, _lineno, text in expressions if rel.name == "tasks.py"
    ]
    assert tasks_exprs, "guard found no tasks.py expressions (vacuous scan)"
    joined = "\n".join(tasks_exprs)
    assert "#status" in joined
    assert "SET status" not in joined
