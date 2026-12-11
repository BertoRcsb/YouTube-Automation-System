"""Spec 017 (skill seo-videos-publicados): quais vídeos publicados mais precisam de SEO.

Lê só os ledgers locais de `medir o canal` (lives e vídeos, mesma idade) e o ledger de
experimentos. Compara cada vídeo com a mediana da própria coorte (``cohort_ranking``).
Respeita o descanso de 28 dias e a regra de uma troca de título por vídeo. Não escreve
nada e não chama a rede.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.application.services.learning.experiments import REST_DAYS, experiments_for
from src.application.services.learning.ledger_store import load_ledger
from src.domain.services.cohort_ranking import VideoObservation, rank_by_cohort

LEDGERS = {"live_performance": "live", "video_performance": "video"}
# ledger metric -> VideoObservation field
METRICS = {
    "views": "views",
    "watch_time_min": "minutes_watched",
    "avg_view_pct": "avg_view_percentage",
    "subs_gained": "subscribers_gained",
}
DEFAULT_AGE = 7
MIN_AGE_DAYS = 7


def _latest_values(ledger: dict, age_days: int) -> dict[str, dict]:
    """video_id -> {"metrics": {...}, "published_at": str|None} at that age (latest observation)."""
    videos: dict[str, dict] = {}
    for key, entry in ledger.items():
        video_id, sep, metric = str(key).partition(":")
        if not sep or metric not in METRICS or not isinstance(entry, dict):
            continue
        rows = [
            obs
            for obs in entry.get("observations") or []
            if (obs.get("dimensions") or {}).get("age_days") == age_days
        ]
        if not rows:
            continue
        last = max(rows, key=lambda obs: str(obs.get("observed_at") or ""))
        item = videos.setdefault(video_id, {"metrics": {}, "published_at": None})
        value = last.get("value")
        item["metrics"][METRICS[metric]] = (
            float(value)
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            else None
        )
        item["published_at"] = item["published_at"] or (last.get("dimensions") or {}).get(
            "published_at"
        )
    return videos


def _days_since(moment: str | None, now: datetime) -> int | None:
    if not moment:
        return None
    try:
        value = datetime.fromisoformat(str(moment).replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None or now.tzinfo is None:
        return None
    return max(0, (now - value).days)


def seo_candidates(
    learning_dir: Path,
    *,
    now: datetime,
    limit: int = 3,
    age_days: int = DEFAULT_AGE,
    hold: set[str] | None = None,
) -> dict:
    """Rank lives and videos against their cohort and return the ones most below it."""
    hold = hold or set()
    observations: list[VideoObservation] = []
    title_locked: set[str] = set()
    for ledger_name, fmt in LEDGERS.items():
        values = _latest_values(load_ledger(ledger_name, base_dir=learning_dir), age_days)
        for video_id, item in values.items():
            experiments = experiments_for(learning_dir, video_id)
            if any(e.get("kind") == "title" for e in experiments):
                title_locked.add(video_id)
            ages = [_days_since(e.get("applied_at"), now) for e in experiments]
            known = [days for days in ages if days is not None]
            last_change = min(known) if known else None
            metrics = item["metrics"]
            observations.append(
                VideoObservation(
                    video_id=video_id,
                    format=fmt,
                    age_days=age_days,
                    views=metrics.get("views"),
                    minutes_watched=metrics.get("minutes_watched"),
                    avg_view_percentage=metrics.get("avg_view_percentage"),
                    subscribers_gained=metrics.get("subscribers_gained"),
                    last_optimized_days_ago=last_change,
                    published_days_ago=_days_since(item["published_at"], now),
                    in_studio_experiment=video_id in hold,
                )
            )
    ranked = rank_by_cohort(observations, rest_days=REST_DAYS, min_age_days=MIN_AGE_DAYS)
    chosen = [video for video in ranked if video.score > 0][:limit]
    return {
        "status": "OK" if chosen else "SEM_CANDIDATOS",
        "idade_da_coorte": age_days,
        "avaliados": len(observations),
        "candidatos": [
            {
                "video_id": video.video_id,
                "formato": video.format,
                "nota": round(video.score, 3),
                "motivos": list(video.reasons),
                "coorte": video.cohort_size,
                "titulo_travado": video.video_id in title_locked,
                "ordem": f"preparar otimização do vídeo {video.video_id}",
            }
            for video in chosen
        ],
    }
