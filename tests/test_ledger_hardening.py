"""Mutation-hardening tests for ``InMemoryLedger`` (public interface only).

Pins cap boundaries, reserve accumulation/rejection, idempotent reserve,
settle success/failure, repeated settle, unknown-task behavior, cap
overwrite, exact ``Decimal(str(x))`` arithmetic, task independence, and
concurrent reserve/settle invariants with exact-value assertions.

Only the public API is exercised: ``set_cap`` / ``reserve`` / ``settle`` /
``remaining``.
"""

import sys
import threading

import pytest

from shared_python.in_memory_ledger import InMemoryLedger

TASK = "task-1"
OTHER_TASK = "task-2"


@pytest.fixture
def ledger():
    return InMemoryLedger()


def assert_remaining(ledger, task_id, expected):
    result = ledger.remaining(task_id)
    assert isinstance(result, float)
    assert result == expected


def assert_reserve(result, expected_success, expected_remaining):
    assert isinstance(result, tuple)
    assert result[0] is expected_success
    assert isinstance(result[1], float)
    assert result == (expected_success, expected_remaining)


# --- 1. Fresh ledger and initial cap ---


def test_remaining_unknown_task_is_zero_on_fresh_ledger(ledger):
    assert_remaining(ledger, "never-seen", 0.0)


def test_set_cap_sets_remaining_exactly(ledger):
    assert ledger.set_cap(TASK, 10.0) is None
    assert_remaining(ledger, TASK, 10.0)
    assert_remaining(ledger, "never-seen", 0.0)


def test_set_cap_is_per_task(ledger):
    ledger.set_cap(TASK, 10.0)
    ledger.set_cap(OTHER_TASK, 2.5)
    assert_remaining(ledger, TASK, 10.0)
    assert_remaining(ledger, OTHER_TASK, 2.5)


def test_ledger_instances_are_independent():
    first = InMemoryLedger()
    second = InMemoryLedger()
    first.set_cap(TASK, 10.0)
    assert_reserve(first.reserve(TASK, "tool-a", 4.0), True, 6.0)
    assert_remaining(second, TASK, 0.0)
    with pytest.raises(KeyError):
        second.reserve(TASK, "tool-a", 1.0)
    assert second.settle(TASK, "tool-a", True, False) is None
    assert_remaining(second, TASK, 0.0)
    assert_remaining(first, TASK, 6.0)


# --- 2. Cap boundary ---


def test_reserve_exactly_at_cap_succeeds(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


@pytest.mark.parametrize(
    ("cap", "expected_after_half"),
    [(10.0, 5.0), (2.5, 1.25), (0.3, 0.15)],
)
def test_reserve_exactly_at_fractional_cap_succeeds(ledger, cap, expected_after_half):
    ledger.set_cap(TASK, cap)
    assert_reserve(ledger.reserve(TASK, "tool-a", cap / 2), True, expected_after_half)
    assert_reserve(ledger.reserve(TASK, "tool-b", cap / 2), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_reserve_just_over_cap_on_fresh_ledger_is_rejected(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.01), False, 10.0)
    assert_remaining(ledger, TASK, 10.0)


def test_reserve_over_remaining_after_partial_is_rejected_and_unchanged(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert ledger.settle(TASK, "tool-a", True, False) is None
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 4.0), True, 3.0)
    # spent (3) + reserved (4) + 3.01 > cap (10): rejected, nothing changes.
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.01), False, 3.0)
    assert_remaining(ledger, TASK, 3.0)
    # Exactly the remaining amount fits: spent+reserved+amount == cap.
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 3. Accumulation ---


def test_reserves_accumulate_until_cap_exhausted(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 4.0), True, 3.0)
    assert_remaining(ledger, TASK, 3.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.01), False, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 4. Over-cap rejection creates no reservation ---


def test_rejected_reserve_creates_no_reservation(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-x", 11.0), False, 10.0)
    assert_remaining(ledger, TASK, 10.0)
    # Settling the rejected id is a no-op in both outcomes.
    ledger.settle(TASK, "tool-x", True, False)
    assert_remaining(ledger, TASK, 10.0)
    ledger.settle(TASK, "tool-x", False, False)
    assert_remaining(ledger, TASK, 10.0)
    # The same id can now be reserved for real: it counts exactly once.
    assert_reserve(ledger.reserve(TASK, "tool-x", 4.0), True, 6.0)
    assert_remaining(ledger, TASK, 6.0)


# --- 5. Idempotent reserve ---


def test_idempotent_reserve_same_amount(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)


@pytest.mark.parametrize("second_amount", [3.0, 0.01, 0.0, 999.0])
def test_idempotent_reserve_ignores_second_amount(ledger, second_amount):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", second_amount), True, 7.0)
    assert_remaining(ledger, TASK, 7.0)


def test_idempotent_reserve_with_spent_and_other_reserved(ledger):
    # cap (20) - spent (4) - reserved (3) == 13, all operands distinct.
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 16.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_reserve(ledger.reserve(TASK, "tool-b", 3.0), True, 13.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 999.0), True, 13.0)
    assert_remaining(ledger, TASK, 13.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 3.0), True, 13.0)
    assert_remaining(ledger, TASK, 13.0)


# --- 6. Settle success / failure ---


def test_settle_success_leaves_remaining_and_constrains_further_reserves(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 6.0)
    # Spent (4) still counts: exactly 6 more fits, 6.01 would not.
    assert_reserve(ledger.reserve(TASK, "tool-b", 6.01), False, 6.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 6.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_settle_success_with_multiple_pending(ledger):
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.0), True, 18.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 18.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 7.0), True, 11.0)
    ledger.settle(TASK, "tool-b", True, False)
    assert_remaining(ledger, TASK, 11.0)
    # Spent is now 9: exactly 11 more fits.
    assert_reserve(ledger.reserve(TASK, "tool-c", 11.0), True, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.01), False, 0.0)


def test_settle_failure_releases_reservation_without_charging(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)
    # Spent untouched (0): the full cap fits again under a new id.
    assert_reserve(ledger.reserve(TASK, "tool-b", 10.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


def test_settle_failure_with_existing_spent_and_other_pending(ledger):
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 5.0), True, 15.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_reserve(ledger.reserve(TASK, "tool-b", 7.0), True, 8.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 3.0), True, 5.0)
    ledger.settle(TASK, "tool-b", False, False)
    # cap (20) - spent (5) - reserved (3) == 12.
    assert_remaining(ledger, TASK, 12.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 12.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 7. was_cancelled is currently ignored (pinned current behavior) ---
# Pinned current behavior, not endorsed semantics: production ignores
# was_cancelled entirely, so (success=True, was_cancelled=True) still
# charges and (success=False, was_cancelled=True) still just releases.


@pytest.mark.parametrize(
    ("success", "was_cancelled", "remaining_after_settle"),
    [
        (True, False, 6.0),
        (True, True, 6.0),
        (False, False, 10.0),
        (False, True, 10.0),
    ],
)
def test_settle_outcome_depends_only_on_success(
    ledger, success, was_cancelled, remaining_after_settle
):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", success, was_cancelled)
    assert_remaining(ledger, TASK, remaining_after_settle)
    # Exactly the post-settle remaining fits under a new id and exhausts it.
    assert_reserve(ledger.reserve(TASK, "tool-b", remaining_after_settle), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 8. Double settle ---


@pytest.mark.parametrize(
    ("first_success", "second_success", "remaining_after_first"),
    [
        (True, True, 6.0),
        (False, False, 10.0),
        (True, False, 6.0),
        (False, True, 10.0),
    ],
)
def test_double_settle_second_is_noop(
    ledger, first_success, second_success, remaining_after_first
):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", first_success, False)
    assert_remaining(ledger, TASK, remaining_after_first)
    ledger.settle(TASK, "tool-a", second_success, False)
    assert_remaining(ledger, TASK, remaining_after_first)
    ledger.settle(TASK, "tool-a", second_success, True)
    assert_remaining(ledger, TASK, remaining_after_first)
    # Neither a second charge nor a second release happened: exactly the
    # post-first-settle remaining still fits.
    assert_reserve(ledger.reserve(TASK, "tool-b", remaining_after_first), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 9. Settle unknown task / unknown tool id ---


@pytest.mark.parametrize(
    ("success", "was_cancelled"),
    [(True, False), (False, False), (True, True), (False, True)],
)
def test_settle_unknown_task_is_noop(ledger, success, was_cancelled):
    assert ledger.settle("unknown-task", "tool-x", success, was_cancelled) is None
    assert_remaining(ledger, "unknown-task", 0.0)
    # No hidden state was created for the unknown task.
    ledger.set_cap("unknown-task", 5.0)
    assert_remaining(ledger, "unknown-task", 5.0)


@pytest.mark.parametrize("success", [True, False])
def test_settle_known_task_unknown_tool_id_is_noop(ledger, success):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    ledger.settle(TASK, "tool-unknown", success, False)
    assert_remaining(ledger, TASK, 7.0)
    # The real reservation is untouched and still releases on failure.
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


def test_settle_unknown_task_does_not_touch_known_task(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 3.0), True, 7.0)
    ledger.settle("ghost-task", "tool-a", True, False)
    assert_remaining(ledger, TASK, 7.0)
    assert_remaining(ledger, "ghost-task", 0.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)


# --- 10. Unknown-task reserve raises, remaining does not ---


@pytest.mark.parametrize("amount", [0.0, 0.01, 5.0])
def test_reserve_unknown_task_raises_key_error(ledger, amount):
    with pytest.raises(KeyError):
        ledger.reserve("unknown-task", "tool-a", amount)
    assert_remaining(ledger, "unknown-task", 0.0)


def test_reserve_unknown_task_raises_even_with_other_known_task(ledger):
    ledger.set_cap(TASK, 10.0)
    with pytest.raises(KeyError):
        ledger.reserve(OTHER_TASK, "tool-a", 1.0)
    assert_remaining(ledger, TASK, 10.0)
    assert_remaining(ledger, OTHER_TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)


# --- 11. Re-reserve after settle ---


def test_re_reserve_same_id_after_settle_success(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 6.0)
    # Fresh reservation under the same id: counts as a new 4.
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 2.0)
    assert_remaining(ledger, TASK, 2.0)
    ledger.settle(TASK, "tool-a", False, False)
    # The second reservation (4) was released; spent (4) remains.
    assert_remaining(ledger, TASK, 6.0)


def test_re_reserve_same_id_after_settle_failure(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 9.0), True, 1.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 1.0)
    # And again after that settle.
    assert_reserve(ledger.reserve(TASK, "tool-a", 1.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 12. set_cap overwrite ---


def test_set_cap_overwrite_preserves_spent(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    ledger.set_cap(TASK, 20.0)
    assert_remaining(ledger, TASK, 16.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 16.0), True, 0.0)


def test_set_cap_overwrite_preserves_reserved_and_pending_reservation(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.set_cap(TASK, 20.0)
    assert_remaining(ledger, TASK, 16.0)
    # The pending reservation survives the overwrite: still idempotent...
    assert_reserve(ledger.reserve(TASK, "tool-a", 999.0), True, 16.0)
    assert_remaining(ledger, TASK, 16.0)
    # ...and still settles for its original amount (failure releases 4).
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 20.0), True, 0.0)


def test_set_cap_overwrite_same_value_preserves_totals(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.set_cap(TASK, 10.0)
    assert_remaining(ledger, TASK, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_remaining(ledger, TASK, 6.0)


def test_set_cap_below_spent_plus_reserved_gives_negative_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert_reserve(ledger.reserve(TASK, "tool-b", 3.0), True, 3.0)
    ledger.set_cap(TASK, 6.0)
    # 6 - spent (4) - reserved (3) == -1, exactly.
    assert_remaining(ledger, TASK, -1.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 0.01), False, -1.0)
    assert_remaining(ledger, TASK, -1.0)
    ledger.set_cap(TASK, 2.0)
    assert_remaining(ledger, TASK, -5.0)
    ledger.set_cap(TASK, 7.0)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.0), True, 0.0)


def test_set_cap_to_zero_with_spent_gives_negative_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 4.0), True, 6.0)
    ledger.settle(TASK, "tool-a", True, False)
    ledger.set_cap(TASK, 0.0)
    assert_remaining(ledger, TASK, -4.0)


# --- 13. Zero cap / zero amount ---


def test_zero_cap_reserve_zero_succeeds_and_positive_fails(ledger):
    ledger.set_cap(TASK, 0.0)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.0), True, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.01), False, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 1.0), False, 0.0)
    assert_remaining(ledger, TASK, 0.0)
    ledger.settle(TASK, "tool-b", True, False)
    assert_remaining(ledger, TASK, 0.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.0), True, 0.0)


def test_zero_amount_reserve_on_positive_cap(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.0), True, 10.0)
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 10.0), True, 0.0)


@pytest.mark.parametrize("success", [True, False])
def test_zero_amount_reserve_is_idempotent_and_settles(ledger, success):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.0), True, 10.0)
    # The zero reservation exists: a huge second amount is idempotent.
    assert_reserve(ledger.reserve(TASK, "tool-a", 999.0), True, 10.0)
    ledger.settle(TASK, "tool-a", success, False)
    assert_remaining(ledger, TASK, 10.0)
    # After settling the zero reservation the id is free again.
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)


# --- 14. Negative amount (pinned current behavior) ---
# Pinned current behavior: a negative amount is accepted and increases
# the remaining budget by its absolute value.


def test_negative_amount_reserve_increases_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-neg", -5.0), True, 15.0)
    assert_remaining(ledger, TASK, 15.0)


def test_negative_reservation_settle_success_keeps_remaining(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-neg", -5.0), True, 15.0)
    ledger.settle(TASK, "tool-neg", True, False)
    assert_remaining(ledger, TASK, 15.0)
    # Spent is now -5: exactly 15 more fits.
    assert_reserve(ledger.reserve(TASK, "tool-b", 15.0), True, 0.0)


def test_negative_reservation_settle_failure_releases_it(ledger):
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-neg", -5.0), True, 15.0)
    ledger.settle(TASK, "tool-neg", False, False)
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 10.0), True, 0.0)


# --- 15. Decimal(str(x)) exact arithmetic ---


def test_tenth_reserves_sum_to_exact_zero(ledger):
    ledger.set_cap(TASK, 0.3)
    assert_remaining(ledger, TASK, 0.3)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.1), True, 0.2)
    assert_remaining(ledger, TASK, 0.2)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.1), True, 0.1)
    assert_remaining(ledger, TASK, 0.1)
    result = ledger.reserve(TASK, "tool-c", 0.1)
    assert result == (True, 0.0)
    assert ledger.remaining(TASK) == 0.0
    assert_reserve(ledger.reserve(TASK, "tool-d", 0.1), False, 0.0)


def test_tenths_settle_to_exact_remaining(ledger):
    ledger.set_cap(TASK, 0.3)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.1), True, 0.2)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.1), True, 0.1)
    assert_reserve(ledger.reserve(TASK, "tool-c", 0.1), True, 0.0)
    ledger.settle(TASK, "tool-a", True, False)
    assert ledger.remaining(TASK) == 0.0
    ledger.settle(TASK, "tool-b", False, False)
    assert ledger.remaining(TASK) == 0.1
    ledger.settle(TASK, "tool-c", True, False)
    assert ledger.remaining(TASK) == 0.1


def test_half_amounts_are_exact(ledger):
    ledger.set_cap(TASK, 5.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.5), True, 2.5)
    assert_reserve(ledger.reserve(TASK, "tool-b", 2.5), True, 0.0)
    assert ledger.remaining(TASK) == 0.0


def test_hundredths_are_exact(ledger):
    ledger.set_cap(TASK, 0.1)
    assert_reserve(ledger.reserve(TASK, "tool-a", 0.07), True, 0.03)
    assert_reserve(ledger.reserve(TASK, "tool-b", 0.03), True, 0.0)
    assert ledger.remaining(TASK) == 0.0


# --- 16. Multiple tasks are independent ---


def test_multiple_tasks_are_independent(ledger):
    ledger.set_cap(TASK, 10.0)
    ledger.set_cap(OTHER_TASK, 20.0)
    # Same tool_use_id on both tasks: reservations are per task.
    assert_reserve(ledger.reserve(TASK, "shared", 3.0), True, 7.0)
    assert_remaining(ledger, OTHER_TASK, 20.0)
    assert_reserve(ledger.reserve(OTHER_TASK, "shared", 9.0), True, 11.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_remaining(ledger, OTHER_TASK, 11.0)
    # Idempotent on each task independently.
    assert_reserve(ledger.reserve(TASK, "shared", 999.0), True, 7.0)
    assert_reserve(ledger.reserve(OTHER_TASK, "shared", 1.0), True, 11.0)
    # Settling one task leaves the other untouched.
    ledger.settle(TASK, "shared", True, False)
    assert_remaining(ledger, TASK, 7.0)
    assert_remaining(ledger, OTHER_TASK, 11.0)
    ledger.settle(OTHER_TASK, "shared", False, False)
    assert_remaining(ledger, OTHER_TASK, 20.0)
    assert_remaining(ledger, TASK, 7.0)
    # Exhausting each task does not bleed into the other.
    assert_reserve(ledger.reserve(OTHER_TASK, "tool-b", 20.0), True, 0.0)
    assert_remaining(ledger, TASK, 7.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 7.0), True, 0.0)
    assert_remaining(ledger, OTHER_TASK, 0.0)
    # Overwriting one cap leaves the other task exactly as it was.
    ledger.set_cap(TASK, 6.0)
    assert_remaining(ledger, TASK, -4.0)
    assert_remaining(ledger, OTHER_TASK, 0.0)


# --- 17. Multiple reservations settle out of order ---


def test_multiple_reservations_settle_out_of_order(ledger):
    ledger.set_cap(TASK, 20.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 2.0), True, 18.0)
    assert_reserve(ledger.reserve(TASK, "tool-b", 5.0), True, 13.0)
    assert_reserve(ledger.reserve(TASK, "tool-c", 7.0), True, 6.0)
    ledger.settle(TASK, "tool-b", True, False)
    assert_remaining(ledger, TASK, 6.0)
    ledger.settle(TASK, "tool-a", False, False)
    assert_remaining(ledger, TASK, 8.0)
    assert_reserve(ledger.reserve(TASK, "tool-d", 8.0), True, 0.0)
    ledger.settle(TASK, "tool-c", True, False)
    assert_remaining(ledger, TASK, 0.0)
    ledger.settle(TASK, "tool-d", False, False)
    assert_remaining(ledger, TASK, 8.0)
    assert_reserve(ledger.reserve(TASK, "tool-e", 8.0), True, 0.0)
    assert_remaining(ledger, TASK, 0.0)


# --- 18. Concurrency invariant ---


def test_concurrent_reserves_and_settles_are_consistent(ledger):
    ledger.set_cap(TASK, 10.0)
    thread_count = 20
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        barrier = threading.Barrier(thread_count)
        results = [None] * thread_count
        errors = []

        def reserve_worker(index):
            try:
                barrier.wait(timeout=30)
                results[index] = ledger.reserve(TASK, f"tool-{index}", 1.0)
            except (KeyError, RuntimeError) as exc:  # asserted below
                errors.append(exc)

        threads = [
            threading.Thread(target=reserve_worker, args=(index,))
            for index in range(thread_count)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        assert all(result is not None for result in results)
        succeeded = [index for index, result in enumerate(results) if result[0]]
        rejected = [result for result in results if not result[0]]
        # Exactly floor(cap / amount) == 10 reservations succeed.
        assert len(succeeded) == 10
        assert len(rejected) == 10
        assert sorted(results[index][1] for index in succeeded) == [
            float(value) for value in range(10)
        ]
        for result in rejected:
            assert result == (False, 0.0)
        assert_remaining(ledger, TASK, 0.0)

        settle_barrier = threading.Barrier(len(succeeded))
        settle_errors = []

        def settle_worker(tool_index):
            try:
                settle_barrier.wait(timeout=30)
                ledger.settle(TASK, f"tool-{tool_index}", True, False)
            except (KeyError, RuntimeError) as exc:  # asserted below
                settle_errors.append(exc)

        settle_threads = [
            threading.Thread(target=settle_worker, args=(index,)) for index in succeeded
        ]
        for thread in settle_threads:
            thread.start()
        for thread in settle_threads:
            thread.join(timeout=30)

        assert settle_errors == []
        # All 10 units are now spent: remaining unchanged, nothing fits.
        assert_remaining(ledger, TASK, 0.0)
        assert_reserve(ledger.reserve(TASK, "tool-extra", 0.01), False, 0.0)
        assert_reserve(ledger.reserve(TASK, "tool-extra-2", 1.0), False, 0.0)
    finally:
        sys.setswitchinterval(old_interval)


# --- 19. Exotic-but-lawful ids and ordering races (survivor adjudication) ---
# Public-API probes for ids/sequences that stress the redundant-default
# paths in set_cap/reserve: None and empty task ids, str subclasses,
# unhashable ids, settle/reserve before any cap, and set_cap racing
# reserve. All expectations are exact observable outcomes.


class TaskIdStr(str):
    """A str-typed task id with plain-str hash/equality."""


@pytest.mark.parametrize(
    "exotic_task_id",
    [None, "", "task-ü-🔥", "  padded  ", TaskIdStr("sub-1")],
)
def test_exotic_task_id_full_lifecycle(ledger, exotic_task_id):
    assert_remaining(ledger, exotic_task_id, 0.0)
    assert ledger.settle(exotic_task_id, "t1", True, False) is None
    with pytest.raises(KeyError):
        ledger.reserve(exotic_task_id, "t1", 1.0)
    assert ledger.set_cap(exotic_task_id, 10.0) is None
    assert_remaining(ledger, exotic_task_id, 10.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 999.0), True, 7.0)
    ledger.settle(exotic_task_id, "t1", False, False)
    assert_remaining(ledger, exotic_task_id, 10.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 4.0), True, 6.0)
    ledger.set_cap(exotic_task_id, 20.0)
    assert_remaining(ledger, exotic_task_id, 16.0)
    # Pending reservation survives the re-cap: still idempotent.
    assert_reserve(ledger.reserve(exotic_task_id, "t1", 999.0), True, 16.0)
    ledger.settle(exotic_task_id, "t1", True, False)
    assert_remaining(ledger, exotic_task_id, 16.0)
    assert_reserve(ledger.reserve(exotic_task_id, "t2", 16.0), True, 0.0)
    assert_remaining(ledger, exotic_task_id, 0.0)


def test_str_subclass_and_plain_str_ids_name_the_same_task(ledger):
    ledger.set_cap(TaskIdStr("xc"), 10.0)
    assert_remaining(ledger, "xc", 10.0)
    assert_reserve(ledger.reserve("xc", "t", 3.0), True, 7.0)
    assert_reserve(ledger.reserve(TaskIdStr("xc"), "t", 999.0), True, 7.0)
    ledger.settle(TaskIdStr("xc"), "t", True, False)
    assert_remaining(ledger, TaskIdStr("xc"), 7.0)
    ledger.set_cap("yc", 10.0)
    assert_reserve(ledger.reserve(TaskIdStr("yc"), "t", 3.0), True, 7.0)
    ledger.settle("yc", "t", False, False)
    assert_remaining(ledger, "yc", 10.0)


def test_none_task_id_is_independent_of_normal_tasks():
    first = InMemoryLedger()
    first.set_cap(None, 10.0)
    first.set_cap("n1", 10.0)
    assert_reserve(first.reserve(None, "t", 3.0), True, 7.0)
    assert_reserve(first.reserve("n1", "t", 4.0), True, 6.0)
    assert_reserve(first.reserve(None, "t", 999.0), True, 7.0)
    first.settle("n1", "t", True, False)
    assert_remaining(first, None, 7.0)
    assert_remaining(first, "n1", 6.0)
    first.settle(None, "t", False, False)
    assert_remaining(first, None, 10.0)

    second = InMemoryLedger()
    second.set_cap("n1", 10.0)
    with pytest.raises(KeyError):
        second.reserve(None, "t", 1.0)
    second.set_cap(None, 10.0)
    assert_reserve(second.reserve(None, "t", 3.0), True, 7.0)
    assert_reserve(second.reserve("n1", "t", 4.0), True, 6.0)
    second.settle(None, "t", False, False)
    assert_remaining(second, None, 10.0)
    assert_remaining(second, "n1", 6.0)


@pytest.mark.parametrize("bad_task_id", [["x"], {"x": 1}, {"s"}])
def test_unhashable_task_id_raises_type_error_everywhere(ledger, bad_task_id):
    with pytest.raises(TypeError):
        ledger.set_cap(bad_task_id, 10.0)
    with pytest.raises(TypeError):
        ledger.reserve(bad_task_id, "t", 1.0)
    with pytest.raises(TypeError):
        ledger.settle(bad_task_id, "t", True, False)
    with pytest.raises(TypeError):
        ledger.remaining(bad_task_id)
    # The failed calls left the ledger pristine and fully usable.
    ledger.set_cap(TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "tool-a", 10.0), True, 0.0)


def test_unhashable_tool_use_id_reserve_raises_settle_is_noop(ledger):
    ledger.set_cap(TASK, 10.0)
    with pytest.raises(TypeError):
        ledger.reserve(TASK, ["t"], 1.0)
    assert_remaining(ledger, TASK, 10.0)
    # Pinned current behavior: settle-with-default swallows the bad id.
    assert ledger.settle(TASK, ["t"], True, False) is None
    assert_remaining(ledger, TASK, 10.0)
    assert_reserve(ledger.reserve(TASK, "t", 10.0), True, 0.0)


def test_settle_and_failed_reserve_before_cap_leave_no_phantom_reservation(ledger):
    assert ledger.settle("s1", "t", True, False) is None
    with pytest.raises(KeyError):
        ledger.reserve("s1", "t", 5.0)
    ledger.set_cap("s1", 10.0)
    # No phantom reservation: the same tool id reserves fresh, exactly once.
    assert_reserve(ledger.reserve("s1", "t", 5.0), True, 5.0)
    ledger.settle("s1", "t", False, False)
    assert_remaining(ledger, "s1", 10.0)
    ledger.settle("s1", "t", True, False)
    assert_remaining(ledger, "s1", 10.0)
    assert_reserve(ledger.reserve("s1", "t", 10.0), True, 0.0)


def test_concurrent_set_cap_and_reserve_race_has_only_legal_outcomes():
    for _trial in range(50):
        raced = InMemoryLedger()
        barrier = threading.Barrier(3)
        outcomes = {}

        def do_set_cap():
            barrier.wait()
            raced.set_cap("race", 10.0)

        def do_reserve():
            barrier.wait()
            try:
                outcomes["reserve"] = raced.reserve("race", "t", 3.0)
            except KeyError:
                outcomes["reserve"] = "KeyError"

        def do_remaining():
            barrier.wait()
            outcomes["remaining"] = raced.remaining("race")

        threads = [
            threading.Thread(target=worker)
            for worker in (do_set_cap, do_reserve, do_remaining)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        # Reserve either lost the race (KeyError, before the cap existed)
        # or won it (exactly (True, 7.0)); never a partial/None-cap outcome.
        assert outcomes["reserve"] in ("KeyError", (True, 7.0))
        assert outcomes["remaining"] in (0.0, 10.0, 7.0)
        expected_final = 7.0 if outcomes["reserve"] == (True, 7.0) else 10.0
        assert_remaining(raced, "race", expected_final)
        if outcomes["reserve"] == (True, 7.0):
            assert_reserve(raced.reserve("race", "t", 999.0), True, 7.0)
            raced.settle("race", "t", False, False)
            assert_remaining(raced, "race", 10.0)
