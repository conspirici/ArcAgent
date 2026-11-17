"""docs/gap_closure_plan.md Phase 5 #1: tier_scoring boundary values and
FR-O.4's is_highest_priority()."""
from types import SimpleNamespace

from backend.app.modules.pipeline.tier_scoring import tier_for_score, is_highest_priority


def test_tier_for_score_boundaries():
    assert tier_for_score(0) == 1
    assert tier_for_score(3) == 1
    assert tier_for_score(4) == 2
    assert tier_for_score(6) == 2
    assert tier_for_score(7) == 3
    assert tier_for_score(9) == 3
    assert tier_for_score(10) == 4
    assert tier_for_score(12) == 4


def test_is_highest_priority_tier_4():
    client = SimpleNamespace(tier=4, current_step="Placement")
    assert is_highest_priority(client) is True


def test_is_highest_priority_expansion_step():
    client = SimpleNamespace(tier=2, current_step="Expansion")
    assert is_highest_priority(client) is True


def test_is_highest_priority_neither():
    client = SimpleNamespace(tier=2, current_step="Placement")
    assert is_highest_priority(client) is False


def test_is_highest_priority_none_client():
    assert is_highest_priority(None) is False
