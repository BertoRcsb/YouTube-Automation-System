"""Architecture checks for the canonical project bootstrap contract."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP_FILES = (
    ROOT / "origins.md",
    ROOT / "AGENTS.md",
    ROOT / "CLAUDE.md",
    ROOT / "README.md",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_bootstrap_files_use_canonical_reading_order() -> None:
    for path in BOOTSTRAP_FILES:
        content = _read(path)
        origins_position = content.index("origins.md")
        readme_position = content.index("README")
        code_positions = [
            position
            for marker in ("código", "code")
            if (position := content.lower().find(marker.lower())) >= 0
        ]

        assert code_positions, f"{path.name} must direct the reader to the code"
        assert origins_position < readme_position < min(code_positions), path.name


def test_bootstrap_contract_has_safe_authority_order() -> None:
    origins = _read(ROOT / "origins.md")
    authority = origins.split("## Autoridade e precedência", maxsplit=1)[1].split(
        "## Fluxo oficial", maxsplit=1
    )[0]
    markers = (
        "regras da plataforma, instruções do sistema e requisitos de segurança",
        "ordem atual e explícita do proprietário",
        "este `origins.md`",
        "`README.md`",
        "defaults e comportamento herdado do código",
    )
    positions = [authority.index(marker) for marker in markers]

    assert positions == sorted(positions)


def test_origins_defines_flow_commands_and_remote_write_gates() -> None:
    origins = _read(ROOT / "origins.md")

    assert "```mermaid" in origins
    for command in (
        "prepara a live",
        "live ativa",
        "status",
        "`\\S`",
        "publicar",
        "pode apagar",
    ):
        assert command in origins

    assert "`prepara a live`, `status` e `\\S` nunca autorizam escrita remota" in origins
    assert "Somente a ordem explícita `live ativa`" in origins
    assert (
        "publicação exige autorização exata dos itens preparados, revisão integral e gates verificados"
        in origins
    )
    assert "são apenas locais com `--no-publish`" in origins
    assert "O registro de ordem não substitui revisão humana." in origins
    assert "aprovações humanas separadas de upload privado e publicação" in origins
    assert "vidIQ é complementar, estritamente opt-in" in origins
    assert "sucesso remoto exige leitura de volta" in origins


def test_removed_bootstrap_dependency_is_not_referenced() -> None:
    removed_filename = "00_" + "LEIA_PRIMEIRO" + "_PLANO_MESTRE.md"

    for path in BOOTSTRAP_FILES:
        assert removed_filename not in _read(path), path.name
