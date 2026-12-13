"""Work around live-shorts package applying one shared --headline to every
eligible candidate in one call: isolate each candidate (temporarily mark the
others ineligible), run package with its own headline/tags, capture the one
resulting metadata record, restore, and finally merge all 7 records into a
single metadata.v2.json.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path

WORKSPACE = Path("storage/live_capture/V0CGur15XXs/shorts_pipeline")
CANDIDATES_PATH = WORKSPACE / "candidates.json"
METADATA_PATH = WORKSPACE / "metadata.v2.json"

PER_CANDIDATE = {
    "short-54c508b4dda8": {  # c1 radio banter
        "headline": "zoeira no radio enquanto o carro capota",
        "tags": ["arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger multiplayer", "arma reforger pvp", "arma reforger mods"],
        "primary_keyword": "arma reforger gameplay",
    },
    "short-3be67f0a5a22": {  # c2 devops banter
        "headline": "papo de devops quase custa a base",
        "tags": ["arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger multiplayer", "arma reforger single player", "arma reforger mods"],
        "primary_keyword": "arma reforger multiplayer",
    },
    "short-cc435e4656cf": {  # c3 sniper hit
        "headline": "sniper confirma o abate a 200 metros",
        "tags": ["arma reforger", "arma reforger sniper", "arma reforger gameplay", "arma reforger ps5", "arma reforger pvp", "arma reforger update"],
        "primary_keyword": "arma reforger sniper",
    },
    "short-3ee6b5e21aab": {  # c4 teammate saved
        "headline": "tiro do parceiro salva a vida por um triz",
        "tags": ["arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger single player", "arma reforger mods", "arma reforger update"],
        "primary_keyword": "arma reforger gameplay",
    },
    "short-2b44b720d7c7": {  # c5 base recaptured
        "headline": "base recapturada na marra do inimigo",
        "tags": ["arma reforger", "arma reforger gameplay", "arma reforger ps5", "playstation 5", "ps5 gameplay", "arma reforger multiplayer"],
        "primary_keyword": "arma reforger multiplayer",
    },
    "short-d2b738cb4650": {  # c6 nvg base defense
        "headline": "visao noturna: abate confirmado sob pressao",
        "tags": ["arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger update", "arma reforger pvp", "arma reforger mods"],
        "primary_keyword": "arma reforger update",
    },
    "short-a1bec4b9a396": {  # c7 nvg roadside kill
        "headline": "caca noturna termina com inimigo no chao",
        "tags": ["arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger sniper", "arma reforger update", "arma reforger mods"],
        "primary_keyword": "arma reforger sniper",
    },
}

RELATED_VIDEO_ID = "V0CGur15XXs"


def main() -> None:
    original = json.loads(CANDIDATES_PATH.read_text())
    all_candidates = original["candidates"]
    records = []

    for target_id, cfg in PER_CANDIDATE.items():
        modified = copy.deepcopy(original)
        for item in modified["candidates"]:
            if item["candidate_id"] != target_id:
                item["eligible"] = False
        CANDIDATES_PATH.write_text(json.dumps(modified, indent=2, ensure_ascii=False))

        cmd = [
            "python3", "-m", "src.interfaces.cli.main", "live-shorts", "package", "V0CGur15XXs",
            "--headline", cfg["headline"],
            "--related-video-id", RELATED_VIDEO_ID,
            "--primary-keyword", cfg["primary_keyword"],
        ]
        for tag in cfg["tags"]:
            cmd += ["--tag", tag]

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"FAILED for {target_id}:", result.stdout, result.stderr, file=sys.stderr)
            CANDIDATES_PATH.write_text(json.dumps(original, indent=2, ensure_ascii=False))
            sys.exit(1)

        meta = json.loads(METADATA_PATH.read_text())
        assert len(meta["candidates"]) == 1, f"expected 1 record, got {len(meta['candidates'])}"
        records.append(meta["candidates"][0])
        print(f"OK {target_id}: {meta['candidates'][0]['title']}")

    # restore candidates.json to original (all eligible as before)
    CANDIDATES_PATH.write_text(json.dumps(original, indent=2, ensure_ascii=False))

    merged = {"schema_version": 2, "live_id": "V0CGur15XXs", "candidates": records}
    METADATA_PATH.write_text(json.dumps(merged, indent=2, ensure_ascii=False))
    print(f"\nWROTE merged metadata for {len(records)} candidates -> {METADATA_PATH}")


if __name__ == "__main__":
    main()
