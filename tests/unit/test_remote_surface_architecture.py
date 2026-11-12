"""T01 — ratchet contra novas superfícies de escrita remota fora do mapa conhecido.

Hoje NÃO existe um gateway único de publicação (isso é trabalho de T02/T07 do
`00_LEIA_PRIMEIRO_PLANO_MESTRE.md`). Este teste não bloqueia os caminhos já
mapeados pelo `remote_surface_mapper` em T01 — ele impede que *novos* arquivos
passem a importar o cliente YouTube diretamente sem passar pela camada
aprovada, para que a dívida não cresça enquanto o gateway canônico não existe.

Quando T07 entregar o gateway único, este teste deve ser substituído por um
que rejeite todos os imports diretos fora dele.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]

REMOTE_CLIENT_MODULES = {
    "src.infrastructure.youtube.youtube_client",
    "src.infrastructure.youtube.youtube_oauth",
}

# Caminhos aprovados hoje: a camada de infraestrutura que define os clientes,
# a camada de aplicação que os usa via Port, e os entrypoints de CLI.
ALLOWED_PREFIXES = (
    "src/infrastructure/youtube/",
    "src/infrastructure/trends/",
    "src/interfaces/cli/",
)
ALLOWED_FILES = {
    "src/application/services/optimization_flow.py",
    "src/application/use_cases/verifying/verify_remote_publication.py",
}

# Scripts avulsos mapeados em T01 (remote_surface_mapper) que fazem bypass
# direto do cliente YouTube. Nenhum item novo pode ser adicionado aqui sem
# que T07 (gateway único) ou T10 (migração/remoção) tenham tratado o caso.
KNOWN_BYPASS_SCRIPTS = {
    "scripts/apply_arma_seo_approved.py",
    "scripts/cancel_live_batch.py",
    "scripts/cancel_two_nonshort_schedules.py",
    "scripts/delete_live_batch_uploads.py",
    "scripts/relaunch_approved_shorts.py",
    "scripts/reschedule_approved_shorts_today.py",
    "scripts/reupload_two_corrected_shorts.py",
    "scripts/schedule_approved_live_shorts.py",
    "scripts/schedule_relaunch_approved_shorts.py",
    "scripts/set_long_video_user_thumbnail.py",
    "scripts/upload_approved_live_short.py",
    "scripts/upload_schedule_live_batch.py",
    "scripts/upload_schedule_live_batch_v2.py",
}


def _imports_remote_client(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in REMOTE_CLIENT_MODULES:
            return True
        if isinstance(node, ast.Import):
            if any(alias.name in REMOTE_CLIENT_MODULES for alias in node.names):
                return True
    return False


def _is_allowed(rel_path: str) -> bool:
    if rel_path in ALLOWED_FILES or rel_path in KNOWN_BYPASS_SCRIPTS:
        return True
    return any(rel_path.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def test_no_new_direct_youtube_client_imports_outside_known_surfaces() -> None:
    offenders = []
    for base in ("src", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            rel_path = path.relative_to(ROOT).as_posix()
            if _imports_remote_client(path) and not _is_allowed(rel_path):
                offenders.append(rel_path)

    assert not offenders, (
        "Novo(s) arquivo(s) importando o cliente YouTube diretamente, fora da "
        "camada aprovada ou do mapa de bypass conhecido (T01): "
        f"{offenders}. Passe pela camada de aplicação/CLI existente, ou "
        "adicione o caminho a KNOWN_BYPASS_SCRIPTS com justificativa se for "
        "um script operacional pontual equivalente aos já mapeados."
    )


def test_known_bypass_scripts_still_exist_and_are_tracked_as_debt() -> None:
    missing = sorted(
        rel for rel in KNOWN_BYPASS_SCRIPTS if not (ROOT / rel).exists()
    )
    assert not missing, (
        f"Scripts removidos de KNOWN_BYPASS_SCRIPTS sem atualizar o teste: {missing}. "
        "Se o script foi apagado, remova-o também desta lista."
    )
