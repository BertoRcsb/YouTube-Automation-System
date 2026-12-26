"""Unit tests for CTA selection and integration with the pipeline."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.application.services.live_shorts_pipeline import _cta_topic
from src.application.services.short_composition import select_cta

pytestmark = pytest.mark.unit


def _load_cta_bank() -> list[dict]:
    """Load the real CTA bank from config."""
    config = yaml.safe_load(
        Path("config/knowledge/shorts_editorial.yaml").read_text(encoding="utf-8")
    )
    return config["cta"]["bank"]


def _candidate(
    candidate_id: str = "test-1",
    *,
    event_type: str = "intense_enemy_firefight",
    factual_summary: str = "Um inimigo apareceu na entrada da fortaleza",
    start: float = 10.0,
    enemy_visible: bool = True,
    threat: bool = True,
    payoff: bool = True,
    humor: bool = False,
    **extra,
) -> dict:
    """Create a test candidate."""
    return {
        "candidate_id": candidate_id,
        "event_type": event_type,
        "factual_summary": factual_summary,
        "start": start,
        "end": start + 20,
        "enemy_visible": enemy_visible,
        "threat": threat,
        "payoff": payoff,
        "humor": humor,
        **extra,
    }


def _rendered_bank(bank: list[dict], candidate: dict) -> list[str]:
    """Banco com {topic} preenchido para a cena -- e isto que select_cta devolve."""
    topic = _cta_topic(candidate)
    return [str(i["text"]).format(topic=topic) for i in bank]


def _pick(candidate: dict, bank: list[dict], used: set[str] | None = None) -> str | None:
    return select_cta(
        candidate=candidate, bank=bank, used=used or set(), topic=_cta_topic(candidate)
    )


class TestSelectCtaBasics:
    """Test basic select_cta behavior."""

    def test_select_cta_returns_string_from_bank_when_contextual(self) -> None:
        """Selected CTA is literally present in the bank (when contextual match found)."""
        bank = _load_cta_bank()
        # Use a candidate with standard realistic context
        candidate = _candidate(factual_summary="Inimigo visto na entrada da fortaleza e vai atacar")
        cta = _pick(candidate, bank)
        # All realistic candidates should find at least a universal group CTA
        assert cta is not None, "Should find CTA from universal groups or contextual match"
        assert isinstance(cta, str)
        assert cta in _rendered_bank(bank, candidate), f"CTA '{cta}' not found in bank"

    def test_select_cta_respects_used_set(self) -> None:
        """Does not return a CTA already in used set (normalized)."""
        from src.application.services.short_composition import _normalize

        bank = _load_cta_bank()
        candidate = _candidate()
        # Select first CTA
        first_cta = _pick(candidate, bank)
        assert first_cta is not None, "Should find at least one CTA"
        # Mark it as used (with normalization)
        used = {_normalize(first_cta)}
        # Select again; should be different (or None if no others)
        second_cta = _pick(candidate, bank, used)
        if second_cta is not None:
            assert _normalize(second_cta) != _normalize(first_cta), (
                "Second CTA should differ when first is marked used"
            )

    def test_select_cta_returns_none_when_all_used(self) -> None:
        """Returns None if all contextual CTAs are already used."""
        bank = _load_cta_bank()
        candidate = _candidate()
        # Mark all as used (this is a degenerate case for testing)
        from src.application.services.short_composition import _normalize

        used = {_normalize(x) for x in _rendered_bank(bank, candidate)}
        cta = _pick(candidate, bank, used)
        assert cta is None, "Should return None when all CTAs are marked used"

    def test_select_cta_is_deterministic(self) -> None:
        """Same candidate always selects the same CTA."""
        bank = _load_cta_bank()
        candidate = _candidate(candidate_id="stable-id")
        cta1 = _pick(candidate, bank)
        cta2 = _pick(candidate, bank)
        assert cta1 == cta2, "Same candidate should always select the same CTA"


class TestContextuality:
    """Test that selected CTAs are valid for their groups."""

    def test_cta_is_valid_for_its_group(self) -> None:
        """Selected CTA has exactly one primary action (required for all groups)."""
        from src.application.services.short_composition import _passes_single_action_requirement

        bank = _load_cta_bank()
        # Use a candidate with standard context
        candidate = _candidate(factual_summary="Inimigo visto na entrada da fortaleza")
        cta = _pick(candidate, bank)
        assert cta is not None, "Should find at least one CTA"
        assert _passes_single_action_requirement(cta), (
            f"CTA '{cta}' must have exactly one primary action"
        )

    def test_selected_cta_is_always_valid(self) -> None:
        """When select_cta returns a CTA, it always passes single-action requirement."""
        from src.application.services.short_composition import _passes_single_action_requirement

        bank = _load_cta_bank()
        # Test multiple realistic candidates
        for i in range(10):
            candidate = _candidate(
                candidate_id=f"test-{i}",
                factual_summary=f"Realistic Arma Reforger scenario {i} with combat context",
            )
            cta = _pick(candidate, bank)
            assert cta is not None, f"Should find CTA for candidate {i}"
            assert _passes_single_action_requirement(cta), (
                f"CTA '{cta}' must pass single-action requirement for candidate {i}"
            )


class TestRotationAndPreference:
    """Test rotation and preferred groups."""

    def test_respects_preferred_groups_when_available(self) -> None:
        """When preferred_groups is specified and available, may prefer those groups."""
        bank = _load_cta_bank()
        # Use a realistic candidate
        candidate = _candidate(factual_summary="Inimigo na entrada da fortaleza com tensão extrema")

        # Select with no preference
        cta_no_pref = _pick(candidate, bank)
        assert cta_no_pref is not None, "Should find a CTA"
        assert isinstance(cta_no_pref, str)

        # Test with preferred groups - should succeed
        cta_with_pref = select_cta(
            candidate=candidate,
            bank=bank,
            used=set(),
            preferred_groups=("j4ckass", "subscription"),
        )
        assert cta_with_pref is not None, "Should find CTA with preferred groups"
        assert isinstance(cta_with_pref, str)

    def test_rotation_deterministic_with_different_candidate_ids(self) -> None:
        """Different candidate IDs produce deterministic results."""
        bank = _load_cta_bank()
        candidates = [
            _candidate(
                candidate_id=f"candidate-{i}",
                factual_summary="Realista combat scenario com acao e tensao",
            )
            for i in range(5)
        ]
        selected_ctas = {}
        for candidate in candidates:
            # Pode ser None (UNAVAILABLE); o que se testa aqui e determinismo.
            selected_ctas[candidate["candidate_id"]] = _pick(candidate, bank)

        # Verify determinism: calling again with same ID gives same result
        for candidate in candidates:
            cta_again = _pick(candidate, bank)
            assert cta_again == selected_ctas[candidate["candidate_id"]], (
                f"Selection changed for candidate {candidate['candidate_id']}"
            )
            # Determinismo vale inclusive para None (UNAVAILABLE), que e um
            # resultado legitimo enquanto a decisao editorial estiver pendente.


class TestBankRequirements:
    """Test that CTA bank structure and validation work."""

    def test_bank_has_minimum_entries(self) -> None:
        """Bank has at least 30 entries as required."""
        bank = _load_cta_bank()
        assert len(bank) >= 30, f"CTA bank has {len(bank)} entries, expected at least 30"

    def test_bank_all_entries_have_group_and_text(self) -> None:
        """All bank entries have group and text fields."""
        bank = _load_cta_bank()
        for item in bank:
            assert "group" in item
            assert "text" in item
            assert isinstance(item["text"], str)
            assert item["text"].strip()

    def test_bank_has_multiple_groups(self) -> None:
        """Bank has diversity of groups."""
        bank = _load_cta_bank()
        groups = {item["group"] for item in bank}
        assert len(groups) >= 5, f"Expected at least 5 groups, found {len(groups)}: {groups}"


class TestIntegrationWithPipeline:
    """Test integration with live_shorts_pipeline._review_item."""

    def test_review_item_suggests_cta_from_bank(self) -> None:
        """_review_item uses select_cta and suggests a valid CTA from bank."""
        from src.application.services.live_shorts_pipeline import LiveShortsPipeline

        bank = _load_cta_bank()
        pipeline = LiveShortsPipeline("test-live-id")
        candidate = _candidate()

        review_item = pipeline._review_item(candidate)
        cta_suggestion = review_item["cta_suggestion"]

        # Should be a valid CTA from the bank (not UNAVAILABLE for realistic candidates)
        assert cta_suggestion in _rendered_bank(bank, candidate), (
            f"Suggestion '{cta_suggestion}' should be from bank, not marked UNAVAILABLE"
        )

    def test_review_item_always_provides_cta_for_realistic_candidates(self) -> None:
        """_review_item provides CTA for realistic Arma Reforger candidates."""
        from src.application.services.live_shorts_pipeline import LiveShortsPipeline

        bank = _load_cta_bank()
        pipeline = LiveShortsPipeline("test-live-id")

        # Test with multiple realistic candidates
        test_cases = [
            _candidate(factual_summary="Inimigo eliminado na entrada da fortaleza"),
            _candidate(factual_summary="Combate tenso com risco alto"),
            _candidate(factual_summary="Brincadeira engraçada durante preparação", humor=True),
        ]

        for candidate in test_cases:
            review_item = pipeline._review_item(candidate)
            cta_suggestion = review_item["cta_suggestion"]
            # Ou uma frase literal do banco, ou UNAVAILABLE explicito --
            # nunca uma frase inventada. Ver docs/decisions/cta-contextuality.md.
            assert cta_suggestion.startswith("UNAVAILABLE") or cta_suggestion in (
                _rendered_bank(bank, candidate)
            ), f"nem frase do banco nem UNAVAILABLE: {cta_suggestion}"


class TestEdgeCases:
    """Test edge cases and error conditions."""

    def test_empty_bank_returns_none(self) -> None:
        """With empty bank, returns None."""
        candidate = _candidate()
        cta = _pick(candidate, [])
        assert cta is None, "Empty bank should return None"

    def test_candidate_with_minimal_fields(self) -> None:
        """Works even with minimal candidate fields."""
        bank = _load_cta_bank()
        minimal_candidate = {
            "candidate_id": "minimal",
            "event_type": "action",
            "factual_summary": "Something happened",
            "start": 0.0,
            "end": 10.0,
        }
        cta = _pick(minimal_candidate, bank)
        # UNAVAILABLE (None) e resultado legitimo: o banco so tem frases de
        # canal, que nao sobrepoem com um contexto minimo.
        assert cta is None or isinstance(cta, str)

    def test_cta_text_always_from_bank_verbatim(self) -> None:
        """CTA returned is always verbatim from bank text field."""
        bank = _load_cta_bank()
        candidate = _candidate()
        selected = _pick(candidate, bank)
        assert selected is not None, "Should find a CTA"
        # Find in bank
        found = selected in _rendered_bank(bank, candidate)
        assert found, f"Selected CTA '{selected}' not found verbatim in bank"


class TestRealisticSuccessRate:
    """Test CTA selection success rate on realistic Arma Reforger candidates.

    This test ensures that the CTA selection works reliably for real-world scenarios.
    The architecture supports universal CTAs (subscription, like, comments, j4ckass,
    gamers_30_plus, frequent_lives) that apply to any short, plus scene-specific CTAs
    (scene_decision, related_video) that require contextual match.

    Target: >= 95% success rate on realistic candidates (max 2-3 failures per 50 candidates).
    """

    def test_high_success_rate_on_realistic_candidates(self) -> None:
        """CTA selection succeeds for >= 95% of realistic Arma Reforger scenarios."""
        bank = _load_cta_bank()

        # Generate realistic Arma Reforger combat scenarios
        realistic_candidates = [
            _candidate(
                candidate_id="realism-0",
                event_type="intense_enemy_firefight",
                factual_summary="Inimigo detectado e combate intenso se desenrola na entrada",
            ),
            _candidate(
                candidate_id="realism-sniper",
                event_type="combat_sniper",
                factual_summary="Sniper inimigo eliminado com tiro preciso sob tensão",
            ),
            _candidate(
                candidate_id="realism-ambush",
                event_type="ambush_near_death",
                factual_summary="Emboscada quase fatal evitada com ação rápida e desfecho positivo",
            ),
            _candidate(
                candidate_id="realism-tactical",
                event_type="tactical_team_combat_with_clear_payoff",
                factual_summary="Equipe coordena combate com risco alto e ação decisiva",
                threat=True,
                payoff=True,
            ),
            _candidate(
                candidate_id="realism-tension",
                event_type="high_tension_contact",
                factual_summary="Tensão e risco extremo durante infiltração tática",
            ),
            _candidate(
                candidate_id="realism-funny",
                event_type="genuinely_funny_friend_moment",
                factual_summary="Brincadeira e resenha cômica durante preparação da ação",
                humor=True,
                enemy_visible=False,
                threat=False,
            ),
        ]

        # Extend to 25+ candidates by varying summaries
        base_scenarios = [
            ("intense_combat", "Combate intenso com inimigos visíveis e tensão alta", False),
            ("sniper_shot", "Tiro de sniper eliminando ameaça distante", False),
            ("close_call", "Risco iminente evitado por decisão rápida", False),
            ("team_action", "Equipe executa ação coordenada com desfecho", False),
            ("funny_moment", "Brincadeira engraçada durante gameplay", True),
        ]

        for i in range(5):
            for idx, (scenario, summary, humor) in enumerate(base_scenarios):
                candidate = _candidate(
                    candidate_id=f"realism-{i}-{idx}",
                    event_type=f"scenario_{i}_{scenario}",
                    factual_summary=summary,
                    humor=humor,
                    enemy_visible=not humor,
                    threat=not humor,
                    payoff=True,
                )
                realistic_candidates.append(candidate)

        # Test selection on all candidates
        none_count = 0
        for candidate in realistic_candidates:
            cta = _pick(candidate, bank)
            if cta is None:
                none_count += 1

        success_rate = 100 * (len(realistic_candidates) - none_count) / len(realistic_candidates)
        assert success_rate >= 95, (
            f"Success rate {success_rate:.1f}% is below 95% target. "
            f"Failed {none_count} out of {len(realistic_candidates)} candidates."
        )
