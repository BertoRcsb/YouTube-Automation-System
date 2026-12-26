"""Tests for rubric_consensus module."""

from src.application.services.rubric_consensus import consense
from src.application.services.rubric_validation import JudgeScore, ValidatedJudgement


class TestConsenseBasics:
    """Basic consensus tests."""

    def test_consense_empty_judgements(self):
        """Empty judgements list returns default result."""
        result = consense(
            [],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.judge_count == 0
        assert result.total == 0
        assert result.auto_pass_allowed is False

    def test_consense_single_judge_blocks_auto_pass(self):
        """With only 1 judge, auto_pass_allowed is always False."""
        judgement = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Very clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Strong hook"),
                "risk": JudgeScore("risk", 5, "hash1", "High risk"),
                "progression": JudgeScore("progression", 5, "hash1", "Good progression"),
                "payoff": JudgeScore("payoff", 5, "hash1", "Great payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legible"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        result = consense(
            [judgement],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.judge_count == 1
        assert result.total == 30
        assert result.auto_pass_allowed is False
        assert "only 1 judge" in result.reasons[0]

    def test_consense_two_judges_minimum_selection(self):
        """Consensus with 2 judges uses minimum, not average."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear from judge 1"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook 1"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 3, "hash1", "Clear from judge 2"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook 2"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        # Should use minimum: clarity=3 (not 4 average), hook_strength=4
        assert result.scores["clarity"] == 3
        assert result.scores["hook_strength"] == 4
        assert result.total == 7

    def test_consense_disagreement_blocks_auto_pass(self):
        """Dispersion >= 2 in any dimension blocks auto-pass."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Very clear"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 3, "hash1", "Somewhat clear"),  # 5-3=2 dispersion
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.judges_disagree is True
        assert result.auto_pass_allowed is False
        assert result.dispersion["clarity"] == 2

    def test_consense_dispersion_less_than_2_no_disagreement(self):
        """Dispersion of 0 or 1 does not trigger judges_disagree."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear 1"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear 2"),  # Same score
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.judges_disagree is False
        assert result.dispersion["clarity"] == 0

    def test_consense_total_24_passes_contract_not_auto_pass(self):
        """Total of 24 passes contract minimum but not auto-pass (which needs 26)."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook"),
                "risk": JudgeScore("risk", 4, "hash1", "Risk"),
                "progression": JudgeScore("progression", 4, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 4, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 4, "hash1", "Legibility"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook"),
                "risk": JudgeScore("risk", 4, "hash1", "Risk"),
                "progression": JudgeScore("progression", 4, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 4, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 4, "hash1", "Legibility"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.total == 24
        assert result.auto_pass_allowed is False
        assert "total 24 < auto_pass_min 26" in result.reasons

    def test_consense_total_26_allows_auto_pass(self):
        """Total of 26 with all conditions met allows auto-pass."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook"),
                "risk": JudgeScore("risk", 4, "hash1", "Risk"),
                "progression": JudgeScore("progression", 4, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 4, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legibility"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook"),
                "risk": JudgeScore("risk", 4, "hash1", "Risk"),
                "progression": JudgeScore("progression", 4, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 4, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legibility"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.total == 26
        assert result.auto_pass_allowed is True

    def test_consense_hard_gate_false_blocks_auto_pass(self):
        """Any hard_gate=False blocks auto-pass."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook"),
                "risk": JudgeScore("risk", 5, "hash1", "Risk"),
                "progression": JudgeScore("progression", 5, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 5, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legibility"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook"),
                "risk": JudgeScore("risk", 5, "hash1", "Risk"),
                "progression": JudgeScore("progression", 5, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 5, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legibility"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": False,  # Failed gate
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.total == 30
        assert result.auto_pass_allowed is False
        assert any("event_by_1_5_seconds" in reason for reason in result.reasons)

    def test_consense_degraded_tier_blocks_auto_pass(self):
        """degraded_tier=True blocks auto-pass even with perfect scores."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook"),
                "risk": JudgeScore("risk", 5, "hash1", "Risk"),
                "progression": JudgeScore("progression", 5, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 5, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legibility"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook"),
                "risk": JudgeScore("risk", 5, "hash1", "Risk"),
                "progression": JudgeScore("progression", 5, "hash1", "Progress"),
                "payoff": JudgeScore("payoff", 5, "hash1", "Payoff"),
                "final_legibility": JudgeScore("final_legibility", 5, "hash1", "Legibility"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=True,  # Fallback only
        )
        assert result.total == 30
        assert result.auto_pass_allowed is False
        assert "degraded_tier" in result.reasons[0]

    def test_consense_reasons_lists_all_blockers(self):
        """reasons list should include ALL blockers, not just first one."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 3, "hash1", "Less clear"),  # Dispersion=2
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": False,  # Blocker 1
                "visual_evidence_complete": False,  # Blocker 2
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=True,  # Blocker 3
        )
        assert len(result.reasons) >= 3
        assert any("event_by_1_5_seconds" in r for r in result.reasons)
        assert any("visual_evidence_complete" in r for r in result.reasons)
        assert any("degraded_tier" in r for r in result.reasons)

    def test_consense_custom_auto_pass_min(self):
        """Custom auto_pass_min threshold can be set."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear 1"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook 1"),
                "risk": JudgeScore("risk", 5, "hash1", "Risk 1"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear 2"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook 2"),
                "risk": JudgeScore("risk", 5, "hash1", "Risk 2"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
            auto_pass_min=10,  # Lower threshold
        )
        assert result.total == 15
        assert result.auto_pass_allowed is True  # 15 >= 10

    def test_consense_custom_auto_pass_min_threshold_respected(self):
        """Custom auto_pass_min is respected."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
            auto_pass_min=10,
        )
        # Total is 8 (min of 4, 4 + min of 4, 4)
        # 8 < 10, so auto_pass should be False
        assert result.total == 8
        assert result.auto_pass_allowed is False


class TestConsenseDispersion:
    """Test dispersion calculation."""

    def test_dispersion_calculated_correctly(self):
        """Dispersion should be max - min."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 5, "hash1", "Clear 1"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 2, "hash1", "Clear 2"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        assert result.dispersion["clarity"] == 3  # 5 - 2


class TestConsenseMultipleDimensions:
    """Test consensus with multiple dimensions."""

    def test_multiple_dimensions_consensus(self):
        """All dimensions included in consensus calculation."""
        j1 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear 1"),
                "hook_strength": JudgeScore("hook_strength", 5, "hash1", "Hook 1"),
                "risk": JudgeScore("risk", 3, "hash1", "Risk 1"),
                "progression": JudgeScore("progression", 4, "hash1", "Prog 1"),
                "payoff": JudgeScore("payoff", 4, "hash1", "Payoff 1"),
                "final_legibility": JudgeScore("final_legibility", 4, "hash1", "Leg 1"),
            },
            discarded={},
            provider="claude",
            model="claude-3-5-sonnet",
        )
        j2 = ValidatedJudgement(
            scores={
                "clarity": JudgeScore("clarity", 4, "hash1", "Clear 2"),
                "hook_strength": JudgeScore("hook_strength", 4, "hash1", "Hook 2"),
                "risk": JudgeScore("risk", 4, "hash1", "Risk 2"),
                "progression": JudgeScore("progression", 5, "hash1", "Prog 2"),
                "payoff": JudgeScore("payoff", 5, "hash1", "Payoff 2"),
                "final_legibility": JudgeScore("final_legibility", 4, "hash1", "Leg 2"),
            },
            discarded={},
            provider="gpt4v",
            model="gpt-4-vision",
        )
        result = consense(
            [j1, j2],
            hard_gates={
                "event_by_1_5_seconds": True,
                "visual_evidence_complete": True,
                "no_idle_over_2_seconds": True,
            },
            degraded_tier=False,
        )
        # Minimum selection
        assert result.scores["clarity"] == 4
        assert result.scores["hook_strength"] == 4  # min(5, 4)
        assert result.scores["risk"] == 3
        assert result.scores["progression"] == 4  # min(4, 5)
        assert result.scores["payoff"] == 4  # min(4, 5)
        assert result.scores["final_legibility"] == 4
        assert result.total == 23
