"""Standalone local recorded gameplay command (spec 033)."""

import json
from pathlib import Path

import click

from src.application.services.channel_profile import expected_channel_id, load_channel_profile
from src.application.services.daily_session_store import VIDEO_ID
from src.application.services.recorded_gameplay import prepare_recorded_gameplay


@click.command("preparar-gameplay-gravada")
@click.argument("target")
@click.option(
    "--source",
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="Exportacao oficial local obrigatoria para um ID de video.",
)
@click.option(
    "--evidence",
    required=True,
    type=click.Path(path_type=Path, exists=True, dir_okay=False),
    help="JSON de revisao audiovisual e atestacao da fonte (SHA-256, canal, alvo e formato nativo).",
)
@click.option(
    "--output-root",
    type=click.Path(path_type=Path, file_okay=False),
    default=Path("storage/recorded_gameplay"),
    show_default=True,
)
def prepare(target, source, evidence, output_root):
    """Prepare uma gameplay independente, sem escrever no YouTube."""
    try:
        video_id = None
        if source is not None:
            if not VIDEO_ID.fullmatch(target):
                raise ValueError("--source exige ID de video como alvo.")
            video_id = target
        else:
            if VIDEO_ID.fullmatch(target) and not Path(target).is_file():
                raise ValueError(
                    "ID requer --source com exportacao oficial local; nenhum download sera feito."
                )
            source = Path(target)
        result = prepare_recorded_gameplay(
            source=source,
            receipt=json.loads(evidence.read_text(encoding="utf-8")),
            profile=load_channel_profile(),
            channel_id=expected_channel_id(),
            output_root=output_root,
            video_id=video_id,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        raise click.ClickException(f"BLOCKED: {exc}") from exc
    click.echo(json.dumps(result, ensure_ascii=False, indent=2))


def register(group):
    group.add_command(prepare)
