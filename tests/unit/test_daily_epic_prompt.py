import asyncio

import pytest

from src.application.services.daily_epic_prompt import (
    MOODS,
    EpicCopyError,
    build_epic_prompt,
    headline_key,
    pick_fallback,
    validate_copy,
    write_daily_copy,
)

GOOD = {
    "cena": "ponte no meio da névoa fria com explosões no horizonte distante",
    "clima": "heroico",
    "linha1": "ninguém",
    "linha2": "recua?",
    "linha3": "vem comigo ao vivo",
}


def test_validate_copy_accepts_and_uppercases():
    copy = validate_copy(GOOD)
    assert copy["linha1"] == "NINGUÉM"
    assert copy["clima"] == "heroico"


@pytest.mark.parametrize(
    "patch",
    [
        {"linha2": "uma linha enorme demais para caber"},
        {"clima": "triste"},
        {"linha1": "VENCEMOS"},
        {"cena": "curta"},
    ],
)
def test_validate_copy_rejects(patch):
    with pytest.raises(EpicCopyError):
        validate_copy({**GOOD, **patch})


def test_validate_copy_rejects_missing_field_and_non_dict():
    missing = {k: v for k, v in GOOD.items() if k != "linha3"}
    with pytest.raises(EpicCopyError):
        validate_copy(missing)
    with pytest.raises(EpicCopyError):
        validate_copy("x")


def test_pick_fallback_deterministic_varies_and_avoids():
    first = pick_fallback("2026-12-01s1")
    assert first == pick_fallback("2026-12-01s1")
    assert first["clima"] in MOODS
    others = {headline_key(pick_fallback(f"2026-12-0{d}s1")) for d in range(1, 9)}
    assert len(others) > 1
    again = pick_fallback("2026-12-01s1", avoid=[first])
    assert again["cena"] != first["cena"] and headline_key(again) != headline_key(first)


def test_build_epic_prompt_contents():
    copy = validate_copy(GOOD)
    solo = build_epic_prompt(copy, {"map": "Everon"})
    for needle in ("NINGUÉM", "RECUA?", "VEM COMIGO AO VIVO", "PS5", "ARMA REFORGER", "SERVIDOR", "J4CKASS E BERTORCSB", "Everon"):
        assert needle in solo
    assert "imagens de referência" not in solo
    assert "imagens de referência" in build_epic_prompt(copy, with_reference=True)


class FakeLLM:
    def __init__(self, response=None, error=None):
        self.response, self.error = response, error

    async def generate(self, prompt, **kw):
        if self.error:
            raise self.error
        return self.response


def _write(llm, avoid=()):
    return asyncio.run(write_daily_copy(llm, {}, avoid, seed_key="k"))


def test_write_daily_copy_llm_ok():
    import json

    copy, source = _write(FakeLLM({"text": json.dumps(GOOD)}))
    assert source == "llm" and copy["linha2"] == "RECUA?"


def test_write_daily_copy_bank_cases():
    import json

    assert _write(FakeLLM({"text": "não é json"}))[1] == "bank"
    assert _write(FakeLLM(error=RuntimeError("boom")))[1] == "bank"
    assert _write(None)[1] == "bank"
    repeated = validate_copy(GOOD)
    assert _write(FakeLLM({"text": json.dumps(GOOD)}), avoid=[repeated])[1] == "bank"
