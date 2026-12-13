"""O selecionador de CTA e o gate de publicacao nao podem divergir.

Regressao medida: ao isentar grupos "universais" da contextualidade dentro de
select_cta, 12/12 das CTAs escolhidas passavam na selecao e eram REJEITADAS
depois por live_shorts_pipeline._validate_metadata. Uma falha tardia no
finalize e muito pior que um UNAVAILABLE honesto na selecao.

Este teste trava a concordancia entre os dois criterios, independente de qual
deles o dono do canal decidir relaxar no futuro (ver
docs/decisions/cta-contextuality.md).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.application.services.live_shorts_pipeline import _cta_topic
from src.application.services.live_shorts_pipeline import _is_contextual_cta as GATE
from src.application.services.short_composition import select_cta

pytestmark = pytest.mark.unit


def _bank() -> list[dict]:
    cfg = yaml.safe_load(
        Path("config/knowledge/shorts_editorial.yaml").read_text(encoding="utf-8")
    )
    return cfg["cta"]["bank"]


def _candidates(n: int = 12) -> list[dict]:
    kinds = ["intense_combat", "sniper_shot", "ambush", "firefight"]
    return [
        {
            "candidate_id": f"c{i}",
            "event_type": kinds[i % len(kinds)],
            "factual_summary": f"Inimigo apareceu e houve troca de tiros no setor {i}",
            "start": 10.0 + i,
            "end": 30.0 + i,
            "enemy_visible": True,
            "threat": True,
            "payoff": True,
            "humor": False,
        }
        for i in range(n)
    ]


def test_selected_cta_always_survives_publication_gate() -> None:
    """Se select_cta devolve algo, o gate TEM de aceitar."""
    bank = _bank()
    rejected: list[tuple[str, str]] = []

    for candidate in _candidates():
        cta = select_cta(
            candidate=candidate, bank=bank, used=set(), topic=_cta_topic(candidate)
        )
        if cta is None:
            continue  # UNAVAILABLE e um resultado legitimo
        if not GATE(cta, candidate):
            rejected.append((candidate["candidate_id"], cta))

    assert not rejected, (
        "select_cta escolheu CTAs que o gate de publicacao rejeita: "
        f"{rejected}. Relaxar um lado sem o outro produz falha tardia no "
        "finalize. Ver docs/decisions/cta-contextuality.md."
    )


def test_gate_and_selector_share_the_same_criterion() -> None:
    """Varre o banco inteiro: aceito pelo selecionador => aceito pelo gate."""
    bank = _bank()
    candidate = _candidates(1)[0]
    topic = _cta_topic(candidate)
    divergent = []
    for item in bank:
        chosen = select_cta(candidate=candidate, bank=[item], used=set(), topic=topic)
        # O banco guarda modelos; select_cta devolve o texto ja preenchido.
        # Comparar o modelo cru com o gate seria comparar coisas diferentes.
        if chosen is not None and not GATE(chosen, candidate):
            divergent.append(chosen)
    assert not divergent, f"criterios divergentes para: {divergent}"
