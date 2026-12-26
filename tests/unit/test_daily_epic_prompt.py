import asyncio
import json
from copy import deepcopy

import pytest

from src.application.services import daily_epic_prompt
from src.application.services.daily_epic_prompt import (
    LAYOUTS,
    TYPE_STYLES,
    EpicCopyError,
    biome,
    build_epic_prompt,
    headline_key,
    is_winter,
    load_universe,
    nvg_position,
    pick_fallback,
    pick_style,
    validate_copy,
    weapon_ids,
    write_daily_copy,
)

GOOD = {
    "cena": "o esquadrão segura a ponte enquanto dezenas de inimigos avançam com blindados",
    "clima": "noite",
    "linha1": "o esquadrão volta pra",
    "linha2": "everon",
    "linha3": "ao vivo",
}
WINTER = {"map": "Everon", "scenario": "Everon no inverno"}


def _body(prompt: str) -> str:
    """Prompt without the forbidden list (which names what must not appear)."""
    return prompt.split("NÃO inclua:")[0]


def test_validate_copy_accepts_and_uppercases():
    copy = validate_copy(GOOD)
    assert copy["linha1"] == "O ESQUADRÃO VOLTA PRA"
    assert copy["linha2"] == "EVERON"
    assert copy["clima"] == "noite"


@pytest.mark.parametrize(
    "patch",
    [
        {"linha2": "palavra principal longa"},
        {"linha1": "uma abertura com mais de cinco palavras"},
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
    first = pick_fallback("2026-12-01s1", context=WINTER)
    assert first == pick_fallback("2026-12-01s1", context=WINTER)
    assert first["clima"] in load_universe()["climas"]
    assert first["linha3"] == "AO VIVO"
    others = {headline_key(pick_fallback(f"2026-12-0{d}s1", context=WINTER)) for d in range(1, 9)}
    assert len(others) > 1
    again = pick_fallback("2026-12-01s1", avoid=[first], context=WINTER)
    assert again["cena"] != first["cena"] and headline_key(again) != headline_key(first)
    validate_copy(first)  # bank output always passes validation


def test_pick_fallback_without_map_skips_map_headlines():
    for day in range(1, 10):
        copy = pick_fallback(f"2026-12-0{day}x", context={})
        assert "{MAPA}" not in copy["linha1"] + copy["linha2"]
        validate_copy(copy)


def test_pick_style_rotates_away_from_recent():
    first = pick_style("2026-12-09s1")
    assert first["layout"] in LAYOUTS and first["tipo"] in TYPE_STYLES
    again = pick_style("2026-12-09s1", avoid=[first])
    assert again["layout"] != first["layout"] and again["tipo"] != first["tipo"]
    recent = [{"layout": key, "tipo": key.replace("L", "T")} for key in LAYOUTS]
    full = pick_style("2026-12-09s1", avoid=recent)
    assert full["layout"] != "L5" and full["tipo"] != "T5"


def test_is_winter():
    assert is_winter(WINTER)
    assert not is_winter({"map": "Texas", "scenario": "fronteira ao pôr do sol"})


def test_build_epic_prompt_winter_universe_and_grammar():
    copy = {**validate_copy(GOOD), **pick_style("k")}
    prompt = build_epic_prompt(copy, WINTER)
    for needle in (
        "O ESQUADRÃO VOLTA PRA",
        "EVERON",
        "AO VIVO",
        "Everon no inverno",
        "neve",
        "GPNVG-18",
        "ÓCULOS DE VISÃO NOTURNA",
        "FAST high-cut",
        "balaclava",
        "PS5",
        "ARMA REFORGER",
        "MultiCam Alpine",
        "Botas de gelo",
        "joelheiras",
        "morteiros",
        "vilas europeias",
        "BERTO RCSB PLAYS | J4CKASS",
        "sem insígnias",
    ):
        assert needle in prompt, needle
    assert any(mark in prompt for mark in load_universe()["marcos"]["everon"])
    body = _body(prompt)
    for banned in (
        "gradiente AMARELO",
        "respingo/respingo",
        "VERMELHA atrás",
        "estendendo",
        "fumaça colorida",
        "Wagner",
        "sangue",
    ):
        assert banned not in body, banned
    assert "sangue" in prompt.split("NÃO inclua:")[1]
    assert prompt.index("MARCA:") < prompt.index("RODAPÉ:")
    assert "imagens de referência" not in prompt
    assert "imagens de referência" in build_epic_prompt(copy, WINTER, with_reference=True)


def test_build_epic_prompt_desert_has_no_snow():
    copy = validate_copy({**GOOD, "linha2": "texas"})
    prompt = build_epic_prompt(copy, {"map": "Texas", "scenario": "fronteira"})
    assert "neve" not in _body(prompt)
    assert "cerca de aço da fronteira" in prompt
    assert "Marpat Desert" in prompt and "Botas táticas de deserto" in prompt


@pytest.mark.parametrize(
    ("context", "expected", "camo"),
    [
        (WINTER, "inverno", "MultiCam Alpine"),
        ({"map": "Texas", "scenario": "fronteira"}, "deserto", "Marpat Desert"),
        ({"map": "Anizay"}, "mata", "Marpat Woodland"),
        ({}, "mata", "Marpat Woodland"),
    ],
)
def test_biome_picks_camouflage(context, expected, camo):
    assert biome(context) == expected
    assert camo in build_epic_prompt(validate_copy(GOOD), context)


def test_weapon_variants_reachable_and_rotate():
    universe = load_universe()
    ids = weapon_ids(universe)
    assert len(ids) == 5
    copy = validate_copy(GOOD)
    for index, weapon_id in enumerate(ids):
        assert universe["armas"][index] in build_epic_prompt({**copy, "arma": weapon_id}, WINTER)
    first = pick_style("2026-12-09s1")
    assert pick_style("2026-12-09s1", avoid=[first])["arma"] != first["arma"]
    seen = {pick_style(f"seed{n}")["arma"] for n in range(60)}
    assert seen == set(ids)


@pytest.mark.parametrize(
    ("map_name", "needle"),
    [("Gulbrand", "Gulbrand"), ("Dagestan", "Dagestan"), ("Daguestão", "Daguestão")],
)
def test_new_maps_use_own_landmarks(map_name, needle):
    prompt = build_epic_prompt(validate_copy(GOOD), {"map": map_name})
    assert f"vila de montanha do {needle}" in prompt or f"vila de {needle}" in prompt


def test_build_epic_prompt_layout_and_type_change_text():
    copy = validate_copy(GOOD)
    a = build_epic_prompt({**copy, "layout": "L1", "tipo": "T1"}, WINTER)
    b = build_epic_prompt({**copy, "layout": "L3", "tipo": "T4"}, WINTER)
    assert LAYOUTS["L1"]["cena"] in a and LAYOUTS["L3"]["cena"] in b
    assert TYPE_STYLES["T4"] in b and TYPE_STYLES["T4"] not in a


def test_load_universe_missing_key(tmp_path):
    bad = tmp_path / "u.yaml"
    bad.write_text("operador: x\n", encoding="utf-8")
    with pytest.raises(EpicCopyError, match="missing keys: equipamento, camuflagem, botas, armas"):
        load_universe(bad)


class FakeLLM:
    def __init__(self, response=None, error=None):
        self.response, self.error = response, error

    async def generate(self, prompt, **kw):
        if self.error:
            raise self.error
        return self.response


def _write(llm, avoid=()):
    return asyncio.run(write_daily_copy(llm, WINTER, avoid, seed_key="k"))


def test_write_daily_copy_llm_ok():
    copy, source, reason = _write(FakeLLM({"text": json.dumps(GOOD)}))
    assert source == "llm" and reason is None
    assert copy["linha2"] == "EVERON" and copy["layout"] in LAYOUTS and copy["tipo"] in TYPE_STYLES


def test_write_daily_copy_bank_cases_with_reason():
    copy, source, reason = _write(FakeLLM({"text": "não é json"}))
    assert source == "bank" and "invalid" in reason and copy["layout"] in LAYOUTS
    assert _write(FakeLLM(error=RuntimeError("boom")))[2].startswith("LLM failed: RuntimeError")
    assert _write(None)[2] == "text LLM unavailable"
    repeated = validate_copy(GOOD)
    assert (
        _write(FakeLLM({"text": json.dumps(GOOD)}), avoid=[repeated])[2]
        == "LLM repeated a recent cover"
    )


def _kind_copy():
    return {**validate_copy(GOOD), **pick_style("kind-test")}


def test_default_kind_is_live_and_identical():
    copy = _kind_copy()
    assert build_epic_prompt(copy, WINTER) == build_epic_prompt(copy, WINTER, kind="live")
    assert "selo pequeno, " in build_epic_prompt(copy, WINTER) and '"AO VIVO"' in build_epic_prompt(
        copy, WINTER
    )


@pytest.mark.parametrize(("kind", "seal"), [("video", "GAMEPLAY"), ("short", "SHORT")])
def test_video_and_short_seal_and_no_ao_vivo(kind, seal):
    prompt = build_epic_prompt(_kind_copy(), WINTER, kind=kind)
    assert f'"{seal}"' in prompt
    assert "AO VIVO" not in prompt and "ao vivo" not in prompt.lower()
    other = "SHORT" if kind == "video" else "GAMEPLAY"
    assert f'"{other}"' not in prompt
    assert "uma live" not in prompt


def test_live_kind_is_the_only_one_with_ao_vivo_seal():
    copy = _kind_copy()
    assert '"AO VIVO"' in build_epic_prompt(copy, WINTER, kind="live")
    assert '"GAMEPLAY"' not in build_epic_prompt(copy, WINTER, kind="live")


def test_nine_sixteen_only_on_short():
    copy = _kind_copy()
    short = build_epic_prompt(copy, WINTER, kind="short")
    assert "9:16" in short and "terço superior" in short
    assert "9:16" not in build_epic_prompt(copy, WINTER, kind="live")
    assert "9:16" not in build_epic_prompt(copy, WINTER, kind="video")
    assert "16:9" in build_epic_prompt(copy, WINTER, kind="video")


def test_kind_keeps_brand_signature_and_rejects_bad_input():
    copy = _kind_copy()
    for kind in ("video", "short"):
        prompt = build_epic_prompt(copy, WINTER, kind=kind)
        assert prompt.index("MARCA:") < prompt.index("RODAPÉ:")
        assert "Botas de gelo" in prompt and "MultiCam Alpine" in prompt
    with pytest.raises(ValueError):
        build_epic_prompt(copy, WINTER, kind="clip")
    with pytest.raises(ValueError, match="AO VIVO"):
        build_epic_prompt({**copy, "linha2": "AO VIVO"}, WINTER, kind="video")


# --- GPNVG-18 sheet (spec 017) -------------------------------------------------


def _nvg_copy():
    copy, _source, _reason = asyncio.run(
        daily_epic_prompt.write_daily_copy(None, {"game": "Arma Reforger"}, [], seed_key="nvg")
    )
    return copy


def _nvg_universe(posicao) -> dict:
    universe = deepcopy(load_universe())
    universe["nvg"]["posicao"] = posicao
    return universe


def _operator_paragraph(prompt: str) -> str:
    return prompt.split("OPERADOR:")[1].split("CENA EM CAMADAS")[0]


@pytest.mark.parametrize("kind", ["live", "video", "short"])
def test_prompt_carries_the_exact_nvg_model(kind):
    prompt = daily_epic_prompt.build_epic_prompt(
        _nvg_copy(), {"game": "Arma Reforger"}, kind=kind, universe=_nvg_universe("rebatido")
    )

    assert "ÓCULOS DE VISÃO NOTURNA (modelo exato" in prompt
    assert "GPNVG-18 de QUATRO tubos" in prompt
    assert "dois pequenos binóculos lado a lado" in prompt
    assert "folha de referência" not in prompt


def test_abaixado_uses_the_lowered_text_not_the_raised_one():
    prompt = daily_epic_prompt.build_epic_prompt(
        _nvg_copy(), {"game": "Arma Reforger"}, universe=_nvg_universe("abaixado")
    )

    assert "posição ABAIXADA" in prompt
    assert "posição REBATIDA" not in prompt
    assert "dois pequenos binóculos" not in prompt


def test_rebatido_uses_the_raised_text_not_the_lowered_one():
    prompt = daily_epic_prompt.build_epic_prompt(
        _nvg_copy(), {"game": "Arma Reforger"}, universe=_nvg_universe("rebatido")
    )

    assert "posição REBATIDA" in prompt
    assert "posição ABAIXADA" not in prompt


def test_variar_alternates_between_seeds_and_is_stable_for_the_same_seed():
    universe = _nvg_universe("variar")
    seeds = [f"cena {n}" for n in range(12)]

    positions = [nvg_position(universe, seed) for seed in seeds]

    assert set(positions) == {"abaixado", "rebatido"}
    assert positions == [nvg_position(universe, seed) for seed in seeds]


@pytest.mark.parametrize("posicao", ["torto", "", None])
def test_invalid_position_falls_back_to_rebatido(posicao):
    assert nvg_position(_nvg_universe(posicao), "qualquer") == "rebatido"


def test_missing_position_falls_back_to_rebatido():
    universe = deepcopy(load_universe())
    del universe["nvg"]["posicao"]

    assert nvg_position(universe, "qualquer") == "rebatido"


def test_posture_line_is_in_the_operator_paragraph():
    prompt = daily_epic_prompt.build_epic_prompt(_nvg_copy(), {"game": "Arma Reforger"})
    operator = _operator_paragraph(prompt)

    assert "Cabeça NIVELADA e ereta" in operator
    assert "o capacete não pende para a frente nem para os lados" in operator


def test_operator_paragraph_no_longer_says_rebatido_para_cima():
    prompt = daily_epic_prompt.build_epic_prompt(_nvg_copy(), {"game": "Arma Reforger"})
    operator = _operator_paragraph(prompt)

    assert "REBATIDO PARA CIMA" not in operator
    assert "GPNVG-18" in operator


def test_nvg_reference_sentence_only_when_the_sheet_is_attached():
    copy = _nvg_copy()

    with_sheet = daily_epic_prompt.build_epic_prompt(copy, {}, with_nvg_reference=True)

    assert "folha de referência do óculos" in with_sheet


def test_nvg_reference_images_reads_the_sheet_from_the_storage_root(tmp_path):
    sheet = tmp_path / "reference_assets" / "nvg_gpnvg18" / "sheet.png"
    sheet.parent.mkdir(parents=True)
    sheet.write_bytes(b"png-bytes")

    assert daily_epic_prompt.nvg_reference_images(tmp_path) == [b"png-bytes"]
    assert daily_epic_prompt.nvg_reference_images(tmp_path / "other") == []


# --- universo por jogo (spec 018, T3) ---------------------------------------------

ARMA = "Arma Reforger"
GT7 = "Gran Turismo 7"
RACE_SCENE = "carro de corrida na pista molhada, faróis acesos sob a chuva"
NEUTRAL_SCENE = "o cenário do jogo em ação, com a câmera acompanhando o movimento"


def _race_copy():
    return {
        **validate_copy(GOOD),
        **pick_style("gt7"),
        "cena": RACE_SCENE,
        "linha1": "a volta decisiva",
        "linha2": "chuva",
    }


def test_resolve_universe_by_game_name():
    resolve = daily_epic_prompt.resolve_universe
    assert (
        resolve(ARMA) == resolve("arma reforger") == resolve(None) == resolve("") == "arma_reforger"
    )
    assert resolve(GT7) == resolve("GT7") == resolve("gran turismo") == "gran_turismo_7"
    assert resolve("Ghost Recon Breakpoint") == "neutro"
    assert resolve("Jogo Desconhecido") == "neutro"


def test_gt7_prompt_has_no_soldier_weapon_nvg_or_military():
    prompt = build_epic_prompt(_race_copy(), {"map": "Nordschleife"}, game=GT7)
    body = _body(prompt).lower()
    for banned in (
        "soldado",
        "arma",
        "fuzil",
        "gpnvg",
        "óculos de visão noturna",
        "militar",
        "explosão",
        "esquadrão",
    ):
        assert banned not in body, banned
    assert '"PS5" e, ao lado, "GRAN TURISMO 7"' in prompt and "canto superior esquerdo" in prompt
    assert "foto realista de UM carro em destaque" in prompt and "sem piloto" in prompt
    assert "Gran Turismo 7 no PS5" in prompt
    forbidden = prompt.split("NÃO inclua:")[1]
    for word in ("soldado", "arma", "fuzil", "GPNVG-18", "militar", "explosão"):
        assert word in forbidden, word


def test_gt7_is_picked_from_context_game_too():
    context = {"game": GT7}
    prompt = build_epic_prompt(_race_copy(), context)
    assert '"GRAN TURISMO 7"' in prompt and "soldado" not in _body(prompt).lower()


def test_gt7_type_never_uses_the_military_stencil():
    prompt = build_epic_prompt({**_race_copy(), "tipo": "T4"}, {}, game=GT7)
    assert TYPE_STYLES["T4"] not in prompt and TYPE_STYLES["T2"] in prompt


def test_arma_prompt_is_unchanged_by_the_game_param():
    copy = {**validate_copy(GOOD), **pick_style("k")}
    assert build_epic_prompt(copy, WINTER, game=ARMA) == build_epic_prompt(copy, WINTER)
    prompt = build_epic_prompt(copy, WINTER, game=ARMA)
    assert "GPNVG-18" in prompt and "ARMA REFORGER" in prompt and "esquadrão" in prompt.lower()


def test_unknown_game_gets_a_neutral_universe():
    copy = {
        **validate_copy(GOOD),
        **pick_style("n"),
        "cena": NEUTRAL_SCENE,
        "linha1": "a melhor jogada",
        "linha2": "hoje",
    }
    prompt = build_epic_prompt(copy, {}, game="Jogo Desconhecido")
    body = _body(prompt).lower()
    for banned in (
        "soldado",
        "arma",
        "gpnvg",
        "óculos de visão noturna",
        "militar",
        "fuzil",
        "esquadrão",
    ):
        assert banned not in body, banned
    assert "JOGO DESCONHECIDO" in prompt
    assert "soldado" in prompt.split("NÃO inclua:")[1]


def test_gameplay_blocks_are_valid_and_arma_is_not_a_gameplay_block():
    block = daily_epic_prompt.load_gameplay_universe("gran_turismo_7")
    proibido = " ".join(block["proibido"]).lower()
    for word in ("soldado", "arma", "fuzil", "gpnvg-18", "militar", "explosão"):
        assert word in proibido, word
    with pytest.raises(EpicCopyError):
        daily_epic_prompt.load_gameplay_universe("arma_reforger")


@pytest.mark.parametrize(
    ("title", "game", "word"),
    [
        ("Selva da Amazônia", ARMA, "selva"),
        ("Texas ao vivo", ARMA, "fronteira"),
        ("Helicóptero de transporte", ARMA, "helicóptero"),
        ("Tanques na vila", ARMA, "blindados"),
        ("Visão noturna", ARMA, "noite"),
        ("Sniper no telhado", ARMA, "atirador"),
        ("Chuva na Nürburgring", GT7, "chuva"),
        ("Nordschleife ao amanhecer", GT7, "nordschleife"),
        ("Drift no Japão", GT7, "drift"),
        ("Endurance 24h", GT7, "endurance"),
    ],
)
def test_scene_from_title_maps_known_words(title, game, word):
    scene = daily_epic_prompt.scene_from_title(title, game)
    assert scene and word.lower() in scene.lower()


def test_scene_from_title_without_known_word_is_none():
    assert daily_epic_prompt.scene_from_title("Sem palavra conhecida", ARMA) is None
    assert daily_epic_prompt.scene_from_title("Chuva", "Jogo Desconhecido") is None
    assert daily_epic_prompt.scene_from_title(None, GT7) is None


# --- trava de jogo nos textos e na validação (spec 018, T4) ---------------------------

GT7_MOODS = tuple(daily_epic_prompt.load_gameplay_universe("gran_turismo_7")["climas"])
SOLDIER_WORDS = ("soldado", "esquadrão", "arma", "blindado", "inimigo", "militar", "helicóptero")


def test_validate_copy_takes_the_moods_of_the_game_universe():
    assert validate_copy({**GOOD, "clima": "chuva_de_dia"}, GT7)["clima"] == "chuva_de_dia"
    assert validate_copy({**GOOD, "clima": "noite"})["clima"] == "noite"
    with pytest.raises(EpicCopyError):
        validate_copy({**GOOD, "clima": "noite"}, GT7)
    with pytest.raises(EpicCopyError):
        validate_copy({**GOOD, "clima": "chuva_de_dia"})


def test_gt7_fallback_bank_has_no_soldier_and_only_its_moods():
    context = {"game": GT7, "map": "Nordschleife"}
    for seed in ("s1", "s2", "s3", "s4", "s5", "s6"):
        row = pick_fallback(seed, context=context)
        text = f"{row['cena']} {row['linha1']} {row['linha2']}".lower()
        assert row["clima"] in GT7_MOODS
        for banned in SOLDIER_WORDS:
            assert banned not in text, banned


def test_arma_fallback_bank_is_the_same_with_or_without_the_game():
    assert daily_epic_prompt._scene_pool(ARMA) == list(daily_epic_prompt.SCENE_BANK)
    assert pick_fallback("k", context=WINTER) == pick_fallback(
        "k", context={**WINTER, "game": ARMA}
    )


class _CapturingLLM:
    def __init__(self, response):
        self.response = response
        self.prompt = None
        self.system = None

    async def generate(self, prompt, **kw):
        self.prompt = prompt
        self.system = kw["metadata"]["system"]
        return self.response


def test_gt7_copy_request_names_the_game_and_its_moods():
    llm = _CapturingLLM({"text": json.dumps({**GOOD, "clima": "chuva_de_dia", "cena": RACE_SCENE})})
    copy, source, reason = asyncio.run(
        write_daily_copy(llm, {"game": GT7, "map": "Nordschleife"}, [], seed_key="gt7")
    )
    assert source == "llm" and reason is None and copy["clima"] == "chuva_de_dia"
    assert "diretor de arte de thumbnails de live de Gran Turismo 7" in llm.system
    assert "chuva_de_dia" in llm.prompt and "dia_ensolarado" in llm.prompt
    assert "esquadrão" not in llm.prompt.lower() and "soldado" not in llm.prompt.lower()


def test_arma_copy_request_keeps_the_original_system_text():
    llm = _CapturingLLM({"text": json.dumps(GOOD)})
    asyncio.run(write_daily_copy(llm, WINTER, [], seed_key="arma"))
    assert llm.system == daily_epic_prompt._SYSTEM
    assert "diretor de arte de thumbnails de live de Arma Reforger" in llm.system
    assert "dia_destruido" in llm.prompt and "chuva_de_dia" not in llm.prompt


# --- estilo estudo_018 e prioridade da cena (spec 018, T13 e T14) ---------------------

ESTUDO = "estudo_018"
SNIPER_TITLE = "Operação noturna numa base: na luneta com visão noturna, você atiraria?"


def _estudo_copy(**changes):
    return {
        "cena": "atirador de precisão deitado com a luneta segura a posição no alto, de olho na linha inimiga",
        "clima": "dia_destruido",
        "linha1": "",
        "linha2": "SNIPER",
        "linha3": "AO VIVO",
        "layout": "L1",
        "tipo": "T1",
        "selo": "texto branco pequeno",
        "arma": "A1",
        **changes,
    }


def test_sem_style_o_prompt_e_o_mesmo_de_sempre():
    copy = validate_copy(
        {**GOOD, "layout": "L2", "tipo": "T3", "selo": "texto branco pequeno", "arma": "A2"}
    )
    context = {"map": "Everon", "scenario": "Everon ao vivo"}
    assert build_epic_prompt(copy, context) == build_epic_prompt(copy, context, style=None)
    assert "AO VIVO" in build_epic_prompt(copy, context)


def test_estudo_018_prompt_is_daytime_one_soldier_and_short_letreiro():
    prompt = build_epic_prompt(_estudo_copy(), {"map": "Everon"}, style=ESTUDO)
    body = _body(prompt)

    assert "cena de DIA" in prompt and "brilho alto e contraste forte" in prompt
    assert "um soldado em destaque" in body
    assert "no máximo 2 figuras ao fundo" in body
    assert 'letreiro: "SNIPER"' in prompt
    assert "letreiro de 1 a 3 palavras" in body
    assert '"PS5 | ARMA REFORGER"' in prompt
    assert "noite" not in body.lower() and "pôr do sol" not in body.lower()
    # sem selo, sem barra de marca no topo, sem o nome do canal e sem a frase de live
    assert "AO VIVO" not in prompt and "CORTE" not in prompt and "GAMEPLAY" not in prompt
    assert "selo pequeno" not in prompt and "rodapé" not in body.lower()
    assert "barra de marca no topo" in prompt and "nome do canal" in prompt
    # GPNVG-18 abaixado, como na ficha: o rebatido saiu como tubos em pé (2026-12-11)
    assert "posição ABAIXADA" in prompt and "posição REBATIDA" not in prompt
    assert "abaixado na frente dos olhos" in prompt
    assert "NUNCA rebatido para cima" in prompt


def test_estudo_018_video_kind_and_no_linha1_text():
    prompt = build_epic_prompt(_estudo_copy(linha2="PILOTO"), {}, kind="video", style=ESTUDO)
    assert "para um vídeo de Arma Reforger" in prompt
    assert 'letreiro: "PILOTO"' in prompt and "AO VIVO" not in prompt
    assert "linha pequena de abertura" not in prompt


def test_estudo_018_rejects_short_other_games_and_unknown_styles():
    with pytest.raises(ValueError, match="16:9"):
        build_epic_prompt(_estudo_copy(), {}, kind="short", style=ESTUDO)
    with pytest.raises(ValueError, match="exists only for"):
        build_epic_prompt(_estudo_copy(), {}, game="Gran Turismo 7", style=ESTUDO)
    with pytest.raises(ValueError, match="unknown cover style"):
        build_epic_prompt(_estudo_copy(), {}, style="estilo_que_nao_existe")
    with pytest.raises(ValueError, match="letreiro"):
        build_epic_prompt(_estudo_copy(linha2=""), {}, style=ESTUDO)


def test_estudo_018_nvg_block_is_always_the_lowered_text():
    # O rebatido saiu como quatro tubos em pé no Codex (2026-12-11): o estudo usa o abaixado.
    universe = load_universe()
    universe = {**universe, "nvg": {**universe["nvg"], "posicao": "rebatido"}}
    prompt = build_epic_prompt(_estudo_copy(), {}, universe=universe, style=ESTUDO)
    assert universe["nvg"]["prompt_abaixado"][:60] in prompt
    assert universe["nvg"]["prompt_rebatido"][:60] not in prompt


def test_titulo_com_papel_vence_lugar_e_hora():
    scene = daily_epic_prompt.scene_from_title(SNIPER_TITLE, ARMA)
    assert "atirador de precisão" in scene.lower()
    assert daily_epic_prompt.clima_from_title(SNIPER_TITLE, ARMA) == "dia_destruido"


def test_titulo_com_lugar_vence_hora_e_clima_acompanha_a_cena():
    assert "selva" in daily_epic_prompt.scene_from_title("Selva noturna", ARMA).lower()
    assert daily_epic_prompt.clima_from_title("Selva noturna", ARMA) == "dia_destruido"
    assert daily_epic_prompt.clima_from_title("Visão noturna", ARMA) == "noite"
    assert daily_epic_prompt.clima_from_title("Visão noturna", "Gran Turismo 7") is None


def test_estudo_pega_a_cena_de_dia_do_titulo_noturno():
    scene = daily_epic_prompt.scene_from_title("Visão noturna", ARMA, style=ESTUDO)
    assert "noite" not in scene.lower() and "dia" in scene.lower()
    assert "noite" in daily_epic_prompt.scene_from_title("Visão noturna", ARMA).lower()
