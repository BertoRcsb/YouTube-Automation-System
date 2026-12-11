"""`secrets set`: aviso de chave cortada (spec 018, T22).

Provedor de segredos falso; nenhum cofre real e nenhuma rede. Os valores de teste nunca
podem aparecer na saída nem no cofre fora do que o próprio teste guardou.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from src.interfaces.cli.secrets_commands import secrets_group

CORTADA = "sk-ant-" + "x" * 40  # 47 caracteres: abaixo de 80
COMPLETA = "sk-ant-" + "y" * 80


class _FakeSecrets:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str) -> None:
        self.store[key] = value

    async def exists(self, key: str) -> bool:
        return key in self.store


@pytest.fixture
def fake_cofre(monkeypatch):
    cofre = _FakeSecrets()
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: cofre)
    return cofre


def _set(args: list[str], text: str | None = None):
    return CliRunner().invoke(secrets_group, ["set", *args], input=text)


def test_stdin_chave_cortada_e_recusada_sem_force(fake_cofre):
    result = _set(["anthropic_api_key", "--from-stdin"], CORTADA + "\n")

    assert result.exit_code == 1
    assert "parece cortado: 47 caracteres" in result.stderr
    assert "--force" in result.stderr
    assert fake_cofre.store == {}
    assert CORTADA not in result.output


def test_stdin_chave_cortada_com_force_grava(fake_cofre):
    result = _set(["anthropic_api_key", "--from-stdin", "--force"], CORTADA + "\n")

    assert result.exit_code == 0
    assert fake_cofre.store == {"anthropic_api_key": CORTADA}
    assert CORTADA not in result.output
    assert "parece cortado" not in result.stderr


def test_stdin_chave_completa_grava_sem_aviso(fake_cofre):
    result = _set(["anthropic_api_key", "--from-stdin"], COMPLETA + "\n")

    assert result.exit_code == 0
    assert fake_cofre.store == {"anthropic_api_key": COMPLETA}
    assert "parece cortado" not in result.stderr
    assert COMPLETA not in result.output


def test_prompt_chave_cortada_pede_confirmacao_e_recusa_no_nao(fake_cofre):
    cortada = "sk-" + "z" * 20  # 23 caracteres: abaixo de 40 para a OpenAI
    result = _set(["openai_api_key"], cortada + "\nn\n")

    assert result.exit_code == 1
    assert "parece cortado: 23 caracteres" in result.stderr
    assert "Salvar mesmo assim?" in result.stdout
    assert fake_cofre.store == {}
    assert cortada not in result.output


def test_prompt_chave_cortada_grava_no_sim(fake_cofre):
    result = _set(["gemini_api_key"], "A" * 20 + "\ny\n")

    assert result.exit_code == 0
    assert fake_cofre.store == {"gemini_api_key": "A" * 20}
    assert "A" * 20 not in result.output


def test_nome_sem_regra_de_formato_passa_direto(fake_cofre):
    result = _set(["YT_CLIENT_ID", "--from-stdin"], "curto\n")

    assert result.exit_code == 0
    assert fake_cofre.store == {"YT_CLIENT_ID": "curto"}
    assert "parece cortado" not in result.stderr
