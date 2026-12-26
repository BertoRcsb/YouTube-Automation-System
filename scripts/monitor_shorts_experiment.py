"""Read-only YouTube checkpoints and same-age cohort comparison."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from statistics import median

from src.application.services.shorts_experiment import BRASILIA, CHECKPOINTS_HOURS, END_DAY, FIRST_DAY
from src.infrastructure.file_locks import locked

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
LEDGER = Path("storage/working/shorts_performance.json")
METRICS = (
    "views", "engagedViews", "shownInFeed", "stayedToWatch", "averageViewDuration",
    "averageViewPercentage", "subscribersGained", "likes", "comments",
)
TOLERANCE = timedelta(minutes=15)
CAPTURES = Path("storage/live_capture")
PUBLIC_STATS = {"views": "viewCount", "likes": "likeCount", "comments": "commentCount"}


def write_json(path: Path, data: dict) -> None:
    target = path.with_suffix(".tmp")
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    target.replace(path)


def comparable_rows(snapshots: list[dict], cohort: str, hours: int, metric: str) -> dict:
    result = {}
    for row in snapshots:
        if row["cohort"] != cohort or row["checkpoint_hours"] != hours:
            continue
        if row.get("scope") != "elapsed_age" or row["format"] != "short":
            continue
        published = datetime.fromisoformat(row["published_at"])
        observed = datetime.fromisoformat(row["observed_at"])
        offset = observed - published - timedelta(hours=hours)
        if offset < timedelta(0) or offset > TOLERANCE:
            continue
        value = row["metrics"].get(metric)
        video_id = row["video_id"]
        if type(value) in (float, int) and (video_id not in result or offset < result[video_id][0]):
            result[video_id] = (offset, value)
    return {"videos": len(result), "median": median(x[1] for x in result.values()) if result else None}


def register_verified(ledger: dict) -> None:
    """Enroll Shorts from the persisted Studio and schedule verification receipts."""
    known = {row["video_id"] for row in ledger["publications"]}
    for path in CAPTURES.glob("**/schedule-verified.json"):
        studio_path = path.with_name("studio-restrictions-verified.json")
        if not studio_path.is_file():
            continue
        receipt = json.loads(path.read_text())
        studio = json.loads(studio_path.read_text())
        if (
            receipt.get("status") != "VERIFIED"
            or receipt.get("channel_id") != CHANNEL
            or studio.get("channel_id") != CHANNEL
            or not receipt.get("payload_sha256")
            or receipt["payload_sha256"] != studio.get("payload_sha256")
        ):
            continue
        shorts = {row["video_id"] for row in studio["items"] if row.get("shorts_tab") is True}
        candidates = {}
        for parent in path.parents:
            candidate_path = parent / "shorts_pipeline" / "candidates.json"
            if candidate_path.is_file():
                candidates = {
                    item["candidate_id"]: item["event_type"]
                    for item in json.loads(candidate_path.read_text())["candidates"]
                }
                break
        for row in receipt["items"]:
            video = row["video_id"]
            if video in known or video not in shorts or row["status"] != "SCHEDULED_VERIFIED":
                continue
            scheduled = datetime.fromisoformat(row["publish_at_utc"])
            if not FIRST_DAY <= scheduled.astimezone(BRASILIA).date() < END_DAY:
                continue
            ledger["publications"].append({
                "video_id": video, "cohort": "two_per_day", "format": "short",
                "scheduled_at": scheduled.isoformat(), "registration_source": str(path),
                "event_type": candidates.get(row["candidate_id"]),
            })
            known.add(video)


def import_snapshots(ledger: dict, path: Path) -> None:
    """Import elapsed-age observations from Studio or preserved historical evidence."""
    seen = {(row["video_id"], row["checkpoint_hours"], row["observed_at"], row.get("source"))
            for row in ledger["snapshots"]}
    for row in json.loads(path.read_text())["snapshots"]:
        if row["format"] != "short" or row["cohort"] not in {"four_per_day", "two_per_day"}:
            raise ValueError("snapshot must be classified as a Short in a known cohort")
        if row["checkpoint_hours"] not in CHECKPOINTS_HOURS or not row.get("source"):
            raise ValueError("snapshot requires a checkpoint and identifiable source")
        for key in ("published_at", "observed_at"):
            if datetime.fromisoformat(row[key]).utcoffset() is None:
                raise ValueError("snapshot timestamps must include a timezone")
        if any(value is not None and type(value) not in (float, int) for value in row["metrics"].values()):
            raise ValueError("metric values must be numeric or null")
        identity = row["video_id"], row["checkpoint_hours"], row["observed_at"], row["source"]
        if identity not in seen:
            ledger["snapshots"].append({**row, "scope": "elapsed_age"})
            seen.add(identity)


def compare(ledger: dict, now: datetime) -> dict:
    snapshots = ledger["snapshots"]
    comparison = {}
    changes = []
    for hours in CHECKPOINTS_HOURS:
        comparison[str(hours)] = {}
        for metric in METRICS:
            baseline = comparable_rows(snapshots, "four_per_day", hours, metric)
            experiment = comparable_rows(snapshots, "two_per_day", hours, metric)
            delta = None
            if baseline["median"] not in (None, 0) and experiment["median"] is not None:
                delta = round(100 * (experiment["median"] / baseline["median"] - 1), 2)
            if hours == 168 and metric in {"engagedViews", "averageViewPercentage", "stayedToWatch"}:
                if delta is not None and min(baseline["videos"], experiment["videos"]) >= 4:
                    changes.append((metric, delta))
            comparison[str(hours)][metric] = {
                "four_per_day": baseline, "two_per_day": experiment, "median_delta_percent": delta,
            }
    latest_possible = datetime.combine(END_DAY - timedelta(days=1), time(19), BRASILIA)
    finalized = now > latest_possible + timedelta(hours=168) + TOLERANCE
    publishing_window_closed = now.astimezone(BRASILIA).date() >= END_DAY
    if not finalized:
        recommendation = "aguardar_fechamento_das_janelas"
    elif len(changes) < 3:
        recommendation = "dados_equivalentes_insuficientes"
    elif dict(changes)["engagedViews"] >= 10 and all(delta >= -5 for _, delta in changes):
        recommendation = "manter_frequencia_em_experimentacao"
    elif any(delta < -5 for _, delta in changes):
        recommendation = "revisar_frequencia_e_variaveis_editoriais"
    else:
        recommendation = "prolongar_medicao_antes_de_consolidar"
    event_types = {row.get("event_type") for row in snapshots if row.get("event_type")}
    event_observations = []
    for event in sorted(event_types):
        evidence = comparable_rows(
            [row for row in snapshots if row.get("event_type") == event],
            "two_per_day", 168, "averageViewPercentage",
        )
        if evidence["videos"] >= 3:
            event_observations.append({"event_type": event, **evidence})
    event_observations.sort(key=lambda item: -item["median"])
    if len(event_observations) >= 2 and event_observations[0]["median"] > event_observations[1]["median"]:
        preferred = event_observations[0]["event_type"]
    else:
        preferred = None

    return {
        "window": {"start": FIRST_DAY.isoformat(), "end_exclusive": END_DAY.isoformat()},
        "status": "FINAL" if finalized else ("COHORT_CLOSED" if publishing_window_closed else "PRELIMINARY"),
        "generated_at": now.isoformat(), "checkpoints": comparison, "recommendation": recommendation,
        "observed_events": event_observations,
        "preferred_event_for_ties": preferred,
        "interpretation": "Comparação observacional de Shorts na mesma idade. Não estabelece causalidade.",
        "bmp_reference": {"published_on": "2026-11-06", "views_reported": 1189,
                          "subscribers_reported": 1, "tags_reported": 9, "source": "relato_do_proprietario"},
    }


async def get_services():
    from googleapiclient.discovery import build

    from src.infrastructure.secrets import get_secret_provider
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    data = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    authorized = data.channels().list(part="id", mine=True).execute().get("items", [])
    if CHANNEL not in {item["id"] for item in authorized}:
        raise RuntimeError("YouTube channel does not match the Shorts experiment")
    analytics = build("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)
    return data, analytics


def analytics_context(analytics, video_id: str, published: datetime, observed: datetime) -> dict:
    """YouTube Analytics API aggregates by Pacific calendar days, not elapsed hours."""
    from zoneinfo import ZoneInfo

    from googleapiclient.errors import HttpError

    pacific = ZoneInfo("America/Los_Angeles")
    start = published.astimezone(pacific).date().isoformat()
    end = observed.astimezone(pacific).date().isoformat()
    requested = "views,engagedViews,averageViewDuration,averageViewPercentage,subscribersGained,likes,comments"
    try:
        result = analytics.reports().query(
            ids="channel==MINE", filters=f"video=={video_id}",
            startDate=start, endDate=end, metrics=requested,
        ).execute()
    except HttpError as exc:
        return {"start_date": start, "end_date": end, "status": f"HTTP_{exc.resp.status}", "metrics": {}}
    values = result.get("rows", [])
    columns = [column["name"] for column in result.get("columnHeaders", [])]
    return {"start_date": start, "end_date": end, "status": "AVAILABLE" if values else "NO_DATA",
            "metrics": dict(zip(columns, values[0])) if values else {}}


async def collect(ledger: dict, now: datetime) -> None:
    pending = []
    collected = {(row["video_id"], row["checkpoint_hours"]) for row in ledger["snapshots"]
                 if row.get("source") == "youtube_data_api"}
    for item in ledger["publications"]:
        anchor = datetime.fromisoformat(item.get("published_at") or item["scheduled_at"])
        for hours in CHECKPOINTS_HOURS:
            elapsed = now - anchor - timedelta(hours=hours)
            limit = TOLERANCE if item.get("published_at") else timedelta(hours=1)
            if timedelta(0) <= elapsed <= limit and (item["video_id"], hours) not in collected:
                pending.append((item, hours))
    if not pending:
        return
    data, analytics = await get_services()
    for item, hours in pending:
        result = data.videos().list(
            part="statistics,snippet,status", id=item["video_id"],
        ).execute().get("items", [])
        if not result or result[0]["snippet"]["channelId"] != CHANNEL:
            continue
        video = result[0]
        if video["status"]["privacyStatus"] != "public":
            continue
        actual = datetime.fromisoformat(video["snippet"]["publishedAt"])
        observed = datetime.now(UTC)
        if not FIRST_DAY <= actual.astimezone(BRASILIA).date() < END_DAY:
            continue
        item["published_at"] = actual.isoformat()
        if not timedelta(0) <= observed - actual - timedelta(hours=hours) <= TOLERANCE:
            continue
        stats = video.get("statistics", {})
        metrics = dict.fromkeys(METRICS)
        metrics.update({key: int(stats[field]) for key, field in PUBLIC_STATS.items() if field in stats})
        ledger["snapshots"].append({
            **item, "checkpoint_hours": hours, "scope": "elapsed_age", "source": "youtube_data_api",
            "observed_at": observed.isoformat(), "metrics": metrics,
            "daily_analytics": analytics_context(analytics, item["video_id"], actual, observed),
        })


def write_report(path: Path, report: dict) -> None:
    window = report["window"]
    rows = [
        "# Experimento de frequência dos Shorts",
        "",
        f"Publicações de {window['start']} até {window['end_exclusive']} (data final exclusiva).",
        "",
        "| Idade | Métrica | Quatro por dia (n; mediana) | Dois por dia (n; mediana) | Diferença |",
        "| --- | --- | --- | --- | --- |",
    ]
    def describe(stats: dict) -> str:
        value = stats["median"]
        return f"{stats['videos']}; {value}" if value is not None else "sem dado equivalente"

    for hours, metrics in report["checkpoints"].items():
        for metric, entry in metrics.items():
            delta = entry["median_delta_percent"]
            change = f"{delta:+.2f}%" if delta is not None else "—"
            rows.append(
                f"| {hours} h | {metric} | {describe(entry['four_per_day'])} | "
                f"{describe(entry['two_per_day'])} | {change} |"
            )
    recommendations = {
        "aguardar_fechamento_das_janelas": "Aguardar os checkpoints de 168 h ainda abertos.",
        "dados_equivalentes_insuficientes": "Revisar quando houver observações suficientes nas mesmas idades.",
        "manter_frequencia_em_experimentacao": "Manter dois por dia em observação.",
        "revisar_frequencia_e_variaveis_editoriais": "Revisar frequência e variáveis editoriais em novo teste.",
        "prolongar_medicao_antes_de_consolidar": "Prolongar a medição antes de consolidar a frequência.",
    }
    rows.extend(["", recommendations[report["recommendation"]], "", report["interpretation"], ""])
    for event in report["observed_events"]:
        rows.append(
            f"- {event['event_type']} teve mediana de {event['median']}% assistido em 168 h "
            f"entre {event['videos']} Shorts com dados equivalentes."
        )
    path.write_text("\n".join(rows), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, default=LEDGER)
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--import-snapshots", type=Path)
    args = parser.parse_args()
    ledger_path = args.ledger
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.with_suffix(".lock").open("a") as lock, locked(lock):
        ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {
            "publications": [], "snapshots": [],
        }
        now = datetime.now(UTC)
        register_verified(ledger)
        if args.import_snapshots:
            import_snapshots(ledger, args.import_snapshots)
        if not args.report_only:
            asyncio.run(collect(ledger, now))
        ledger["experiment"] = compare(ledger, now)
        write_json(ledger_path, ledger)
        if ledger["experiment"]["status"] in {"COHORT_CLOSED", "FINAL"}:
            write_report(ledger_path.with_name("shorts-experiment-report.md"), ledger["experiment"])


if __name__ == "__main__":
    os.umask(0o077)
    main()
