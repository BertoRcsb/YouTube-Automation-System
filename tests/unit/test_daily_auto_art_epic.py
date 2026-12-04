import io
import json

from PIL import Image, ImageDraw

from src.application.ports.providers import GeneratedImage
from src.application.services.daily_thumbnail_ledger import load_entries
from src.interfaces.cli import daily_commands


def _image_bytes():
    image = Image.new("RGB", (1600, 900), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    draw.ellipse((100, 100, 900, 800), fill=(250, 10, 10))
    draw.rectangle((1000, 50, 1500, 400), fill=(10, 10, 250))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


class FakeProvider:
    name = "fake"

    def __init__(self, available=True):
        self.available, self.prompts = available, []

    async def is_available(self):
        return self.available

    async def generate(self, prompt, **kw):
        self.prompts.append(prompt)
        return [GeneratedImage(
            image_bytes=_image_bytes(), mime="image/png", provider="fake", model="m", prompt=prompt,
            negative_prompt=None, width=1600, height=900, cost_usd_estimate=None,
        )]


class FakeStore:
    def __init__(self, directory):
        self._dir = directory

    def directory(self, session_id):
        return self._dir

    def load(self, session_id):
        return {"session_id": session_id, "date": "2026-12-04", "context": {"map": "Everon"}}


class FakeWorkflow:
    def __init__(self):
        self.attached = []

    def attach_art(self, session_id, **kw):
        self.attached.append((session_id, kw))


def _setup(monkeypatch, tmp_path, provider):
    storage = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_PATH", str(storage))
    session_dir = tmp_path / "session"
    session_dir.mkdir()

    class FakeRegistry:
        def __init__(self, secrets):
            pass

        async def primary_text(self):
            return None

        async def image_providers(self):
            return [provider]

    monkeypatch.setattr("src.infrastructure.ai.registry.ProviderRegistry", FakeRegistry)
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: None)
    return storage, session_dir


def test_auto_art_generates_and_records(monkeypatch, tmp_path):
    provider = FakeProvider()
    storage, session_dir = _setup(monkeypatch, tmp_path, provider)
    workflow = FakeWorkflow()
    result = daily_commands._auto_art(workflow, FakeStore(session_dir), "s1")
    assert result["status"] == "GENERATED", result
    assert result["copy_source"] == "bank"
    assert Image.open(session_dir / "thumbnail-auto.jpg").size == (1280, 720)
    prompt_file = (session_dir / "thumbnail-prompt.md").read_text(encoding="utf-8")
    assert result["copy"]["linha2"] in prompt_file
    assert workflow.attached and workflow.attached[0][1]["attestation"]["official_logos_verified"] is False
    entries = load_entries(storage)
    assert [e["key"] for e in entries] == ["generated:s1"]
    assert entries[0]["provider"] == "fake" and "dhash" in entries[0]


def test_auto_art_fallback_prompt_records_without_dhash(monkeypatch, tmp_path):
    storage, session_dir = _setup(monkeypatch, tmp_path, FakeProvider(available=False))
    workflow = FakeWorkflow()
    result = daily_commands._auto_art(workflow, FakeStore(session_dir), "s2")
    assert result["status"] == "FALLBACK_PROMPT"
    assert not workflow.attached
    text = (session_dir / "thumbnail-prompt.md").read_text(encoding="utf-8")
    for key in ("linha1", "linha2", "linha3"):
        assert result["copy"][key] in text
    assert result["prompt"] in text
    entry = load_entries(storage)[0]
    assert entry["key"] == "generated:s2" and entry["provider"] is None and "dhash" not in entry
    json.dumps(entry)
