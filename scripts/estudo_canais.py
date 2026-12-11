"""Pesquisa de canais da spec 018, para o Hermes rodar sozinho. Só leitura no YouTube.

Faz o que o estudo de 2026-12-11 fez à mão:
1. coleta os últimos 50 vídeos de cada canal de ``storage/market/channels.json``
   (playlistItems + videos.list, ~2 unidades de cota por canal; sem search.list);
2. outlier = views ≥ 2× a mediana do próprio canal, no mesmo formato;
3. análise dos títulos (outliers × demais), horários, duração e tags por grupo e formato;
4. perfil objetivo das capas e folhas de contato (os 16 maiores outliers de cada grupo).

Grava em ``storage/market/``:
- ``study-<data>.json``;
- ``analysis-titles-<data>.json``;
- ``analysis-thumbs-<data>.json``;
- ``sheets/<data>/*.jpg``.

Imprime um resumo curto para o agente.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import statistics as st
import sys
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from src.application.services.natural_text import check_natural  # noqa: E402


def _prepare_environment() -> None:
    """Only when the script really runs: importing it (tests) must not touch cwd or the env."""
    os.chdir(ROOT)
    os.environ.setdefault("ALLOW_INSECURE_KEYRING", "1")
    os.environ.setdefault("PYTHON_KEYRING_BACKEND", "keyrings.alt.file.PlaintextKeyring")
    load_dotenv()


MARKET = ROOT / "storage" / "market"
BRT = timezone(timedelta(hours=-3))
GAME_WORDS = {"arma": ["arma", "reforger"], "gt7": ["gran turismo", "gt7"], "ps5": ["ps5"]}
EMOJI = re.compile("[\U0001f300-\U0001faff☀-➿]")
SHEET_SETS = {
    "arma": lambda v: v["grupo"] in ("arma_br", "arma_int") and v["format"] in ("long", "live"),
    "gt7": lambda v: v["grupo"] in ("gt7_int", "gt7_br") and v["format"] in ("long", "live"),
    "ps5_br": lambda v: v["grupo"] == "ps5_br" and v["format"] in ("long", "live"),
    "proprio": lambda v: v["grupo"] == "proprio" and v["format"] in ("long", "live"),
    "arma_short": lambda v: v["grupo"] in ("arma_br", "arma_int") and v["format"] == "short",
    "gt7_short": lambda v: v["grupo"] in ("gt7_int", "gt7_br") and v["format"] == "short",
}
_SUPERLATIVE_WORDS = frozenset(
    ["most", "least", "deadliest", "best", "worst", "biggest", "smallest", "mais", "menos", "melhor", "pior", "maior", "menor"]
)
_FIRST_PERSON_WORDS = frozenset(
    ["eu", "me", "meu", "meus", "minha", "minhas", "nosso", "nossa", "nós", "i", "my", "we", "our"]
)
# Verbos conjugados frequentes (PT e EN), com acento como está no título: heurística de
# "tem verbo evidente", não um dicionário. Comparadas em minúsculas.
_VERB_FORMS = frozenset(
    [
        "é", "são", "está", "estão", "tem", "têm", "vai", "vou", "faz", "fazer", "pode", "podem",
        "resolve", "resolvem", "corri", "caiu", "consegui", "morreu", "morri", "ganhei",
        "perdi", "venci", "vence", "sobrou", "sobra", "ficou", "fica", "chega", "chegou",
        "acabou", "acaba", "roubou", "matou", "matei", "derrubou", "explodiu", "explode",
        "quer", "quero", "sabe", "sei", "virou", "vira", "is", "are", "was", "were", "can",
        "do", "does", "did", "got", "get", "gets", "win", "wins", "won", "kills", "killed",
        "dies", "died", "beat", "beats", "fails", "failed", "makes", "made", "take", "takes",
        "took", "go", "goes", "went", "find", "found", "survive", "survived", "need", "needs",
        "want", "wants", "play", "plays", "played", "fight", "fights",
    ]
)
_VS_RE = re.compile(r"(?<!\w)(vs|versus|x)(?!\w)")
_STANDALONE_NUMBER_RE = re.compile(r"(?<!\w)\d+(?!\w)")
_TOKEN_RE = re.compile(r"[a-zà-ÿ0-9]+")


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )


async def collect(today: str) -> list[dict]:
    from src.application.services.channel_outliers import fetch_recent_videos, outlier_scores
    from src.interfaces.cli.daily_commands import _read_client

    channels = json.loads((MARKET / "channels.json").read_text(encoding="utf-8"))
    service = (await _read_client()).service
    videos: list[dict] = []
    errors: list[str] = []
    for group, rows in channels["grupos"].items():
        for row in rows:
            uploads = row.get("uploads")
            if not uploads:
                continue
            try:
                found = await fetch_recent_videos(service, uploads, limit=50)
            except Exception as exc:  # one channel never blocks the study
                errors.append(f"{row.get('title')}: {type(exc).__name__}")
                continue
            for video in found:
                video["grupo"] = group
            videos.extend(found)
    scored = outlier_scores(videos, datetime.now(UTC))
    for video in scored:
        if hasattr(video.get("published_at"), "isoformat"):
            video["published_at"] = video["published_at"].isoformat()
    (MARKET / f"study-{today}.json").write_text(
        json.dumps({"coletado_em": today, "videos": scored, "erros": errors}, ensure_ascii=False),
        encoding="utf-8",
    )
    return scored


def _features(video: dict) -> dict[str, bool]:
    title = video["title"] or ""
    folded = _fold(title)
    letters = [c for c in title if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    words = GAME_WORDS.get(video["grupo"].split("_")[0], [])
    return {
        "pergunta": "?" in title,
        "numero": bool(re.search(r"\d", title)),
        "caixa_alta_50": caps >= 0.5,
        "emoji": bool(EMOJI.search(title)),
        "exclamacao": "!" in title,
        "pipe_ou_traco": "|" in title or " - " in title,
        "jogo_no_comeco": any(w in _fold(title[:30]) for w in words),
        "ao_vivo_live": bool(re.search(r"\b(live|ao vivo)\b", folded)),
        "curto_ate_50": len(title) <= 50,
        "primeira_pessoa": bool(re.search(r"\b(i|my|eu|meu|minha|we|nos)\b", folded)),
    }


def _median(values) -> float | None:
    clean = [v for v in values if v is not None]
    return round(st.median(clean)) if clean else None


def classify_short_title(title: str) -> list[str]:
    """Padrões simples de título de Short. Função pura, sem rede.

    Rótulos possíveis: pergunta, x_vs_y, numero, superlativo, primeira_pessoa,
    rotulo_de_evento (mesma ideia de ``check_natural``, kind="titulo_short") e
    conceito_curto (até 5 palavras e sem verbo evidente). Lista vazia se nada bate.
    """
    text = (title or "").strip()
    if not text:
        return []
    folded_words = re.findall(r"[a-z0-9]+", _fold(text))
    words = _TOKEN_RE.findall(text.lower())
    labels: list[str] = []
    if "?" in text:
        labels.append("pergunta")
    if _VS_RE.search(_fold(text)):
        labels.append("x_vs_y")
    if _STANDALONE_NUMBER_RE.search(text):
        labels.append("numero")
    if any(w in _SUPERLATIVE_WORDS for w in folded_words):
        labels.append("superlativo")
    if any(w in _FIRST_PERSON_WORDS for w in words) or "a gente" in " ".join(folded_words):
        labels.append("primeira_pessoa")
    if any(p.startswith("parece rótulo de evento") for p in check_natural(text, kind="titulo_short")):
        labels.append("rotulo_de_evento")
    if len(words) <= 5 and not any(w in _VERB_FORMS for w in words):
        labels.append("conceito_curto")
    return labels


def top_short_titles(videos: list[dict], n: int = 8) -> dict[str, list[dict]]:
    """Os ``n`` Shorts de maior razão por grupo, com os rótulos de ``classify_short_title``. Pura."""
    by_group: dict[str, list[dict]] = defaultdict(list)
    for video in videos:
        if video.get("format") == "short" and video.get("ratio") is not None and video.get("title"):
            by_group[video["grupo"]].append(video)
    return {
        group: [
            {
                "ratio": round(v["ratio"], 1),
                "views": v.get("views"),
                "canal": v.get("channel_title"),
                "titulo": v["title"],
                "rotulos": classify_short_title(v["title"]),
            }
            for v in sorted(rows, key=lambda v: -v["ratio"])[:n]
        ]
        for group, rows in sorted(by_group.items())
    }


def analyze_titles(videos: list[dict], today: str) -> dict:
    groups: dict[tuple, list] = defaultdict(list)
    for video in videos:
        if video.get("ratio") is not None:
            groups[(video["grupo"], video["format"])].append(video)
    result = {}
    for (group, fmt), rows in sorted(groups.items()):
        out = [v for v in rows if v["outlier"]]
        rest = [v for v in rows if not v["outlier"]]
        if len(out) < 5 or len(rest) < 5:
            continue
        diffs = {}
        for key in _features(rows[0]):
            po = 100 * sum(_features(v)[key] for v in out) / len(out)
            pr = 100 * sum(_features(v)[key] for v in rest) / len(rest)
            diffs[key] = {"outliers_pct": round(po), "demais_pct": round(pr), "dif_pp": round(po - pr)}
        result[f"{group}|{fmt}"] = {
            "n_outliers": len(out),
            "n_demais": len(rest),
            "titulo": diffs,
            "duracao_min_mediana": [
                _median([v["duration_seconds"] / 60 for v in out if v.get("duration_seconds")]),
                _median([v["duration_seconds"] / 60 for v in rest if v.get("duration_seconds")]),
            ],
            "top_outliers": [
                {"ratio": round(v["ratio"], 1), "views": v["views"], "canal": v["channel_title"], "titulo": v["title"]}
                for v in sorted(out, key=lambda v: -v["ratio"])[:8]
            ],
            "hora_brt_outliers": sorted(
                {
                    h: sum(1 for v in out if datetime.fromisoformat(v["published_at"]).astimezone(BRT).hour == h)
                    for h in range(24)
                }.items(),
                key=lambda x: -x[1],
            )[:3],
        }
    (MARKET / f"analysis-titles-{today}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return result


def analyze_thumbs(videos: list[dict], today: str) -> dict:
    from PIL import Image, ImageDraw

    from src.application.services.thumb_market import visual_profile
    from src.infrastructure.youtube.thumbnail_fetch import fetch_official_thumbnail

    thumbs = MARKET / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)
    sheets = MARKET / "sheets" / today
    sheets.mkdir(parents=True, exist_ok=True)

    def get(video: dict) -> Path | None:
        path = thumbs / f"{video['video_id']}.jpg"
        if not path.exists():
            try:
                path.write_bytes(
                    fetch_official_thumbnail(f"https://i.ytimg.com/vi/{video['video_id']}/hqdefault.jpg")
                )
            except Exception:
                return None
        return path

    result = {}
    for name, keep in SHEET_SETS.items():
        rows = [v for v in videos if keep(v) and v.get("ratio")]
        if name == "proprio":
            top = sorted(rows, key=lambda v: -v["ratio"])[:16]
            typical = sorted(rows, key=lambda v: v["ratio"])[:16]
        else:
            top = sorted([v for v in rows if v["outlier"]], key=lambda v: -v["ratio"])[:40]
            typical = [v for v in rows if 0.7 <= v["ratio"] <= 1.3][:40]
        with ThreadPoolExecutor(8) as pool:
            top_paths = list(pool.map(get, top))
            typ_paths = list(pool.map(get, typical))

        def profile(paths):
            found = [visual_profile(p.read_bytes()) for p in paths if p]
            if not found:
                return {}, 0
            keys = [k for k, v in found[0].items() if isinstance(v, (int, float))]
            return {k: round(st.mean(f[k] for f in found), 3) for k in keys}, len(found)

        (p_top, n_top), (p_typ, n_typ) = profile(top_paths), profile(typ_paths)
        result[name] = {"outliers": p_top, "n_outliers": n_top, "tipicos": p_typ, "n_tipicos": n_typ}
        for tag, paths, chosen in (("outliers", top_paths, top), ("tipicos", typ_paths, typical)):
            pairs = [(p, v) for p, v in zip(paths, chosen, strict=False) if p][:16]
            if not pairs:
                continue
            width, height = 480, 270
            sheet = Image.new("RGB", (width * 4, (height + 22) * ((len(pairs) + 3) // 4)), "black")
            draw = ImageDraw.Draw(sheet)
            for i, (path, video) in enumerate(pairs):
                image = Image.open(path).convert("RGB")
                w, h = image.size
                top_y = (h - w * 9 // 16) // 2
                image = image.crop((0, top_y, w, top_y + w * 9 // 16)).resize((width, height))
                x, y = (i % 4) * width, (i // 4) * (height + 22)
                sheet.paste(image, (x, y))
                draw.text((x + 4, y + height + 4), f"{video['ratio']:.1f}x {video['channel_title'][:22]}", fill="white")
            sheet.save(sheets / f"{name}_{tag}.jpg", quality=80)
    (MARKET / f"analysis-thumbs-{today}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return result


def main() -> int:
    _prepare_environment()
    today = datetime.now(BRT).date().isoformat()
    videos = asyncio.run(collect(today))
    titles = analyze_titles(videos, today)
    thumbs = analyze_thumbs(videos, today)
    print(f"# Pesquisa de canais {today}")
    print(f"vídeos: {len(videos)} · outliers: {sum(1 for v in videos if v.get('outlier'))}")
    print(f"arquivos: storage/market/study-{today}.json, analysis-titles-{today}.json, analysis-thumbs-{today}.json")
    print(f"folhas de contato (imagens): storage/market/sheets/{today}/")
    print("\n## Títulos (diferenças ≥ 12 pontos e top outliers)")
    for key, res in titles.items():
        big = {k: v["dif_pp"] for k, v in res["titulo"].items() if abs(v["dif_pp"]) >= 12}
        print(f"- {key}: outliers={res['n_outliers']} demais={res['n_demais']} difs={big}")
        for row in res["top_outliers"][:3]:
            print(f"    {row['ratio']}x {row['views']} | {row['canal']} | {row['titulo'][:90]}")
    print("\n## Shorts: 8 títulos de maior razão por grupo (padrões do título)")
    for group, rows in top_short_titles(videos).items():
        print(f"- {group}")
        for row in rows:
            print(f"    {row['ratio']}x {row['views']} | {row['canal']} | {row['titulo'][:90]} | {','.join(row['rotulos']) or '-'}")
    print("\n## Capas (perfil objetivo: outliers × típicos)")
    for name, res in thumbs.items():
        print(f"- {name} (n={res['n_outliers']}/{res['n_tipicos']}): outliers={res['outliers']} típicos={res['tipicos']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
