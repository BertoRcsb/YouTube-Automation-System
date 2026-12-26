from src.application.services.channel_links import (
    INSTAGRAM_URL,
    SITE_URL,
    ensure_links_block,
    has_links,
)


def test_block_goes_after_first_paragraph():
    text = ensure_links_block("Primeira linha.\n\nCorpo da descrição.\n\n#tag")
    first, second, *_ = text.split("\n\n")
    assert first == "Primeira linha."
    assert SITE_URL in second and INSTAGRAM_URL in second
    assert text.endswith("#tag")


def test_idempotent():
    once = ensure_links_block("Abertura.\n\nCorpo.")
    assert ensure_links_block(once) == once
    assert once.count(SITE_URL) == 1


def test_empty_and_single_paragraph():
    assert has_links(ensure_links_block(""))
    assert has_links(ensure_links_block("Só uma linha."))


def test_respects_byte_limit_by_cutting_tail_paragraphs():
    body = "\n\n".join(f"Parágrafo {i} " + "x" * 300 for i in range(30))
    text = ensure_links_block("Abertura.\n\n" + body, limit=5000)
    assert len(text.encode("utf-8")) <= 5000
    assert has_links(text)
    assert text.startswith("Abertura.")


def test_huge_first_paragraph_still_leaves_room_for_the_links():
    for body in ("palavra " * 700, "á" * 6000, "palavra " * 700 + "\n\nCorpo."):
        text = ensure_links_block(body, limit=5000)
        assert len(text.encode("utf-8")) <= 5000
        assert has_links(text)


def test_prepare_links_only_changes_only_the_description(tmp_path):
    from src.application.services.daily_optimize import OptimizeError, prepare_links_only

    class Client:
        def __init__(self, description):
            self.description = description

        async def get_video_details(self, video_id):
            return {
                "channel_id": "UC1",
                "title": "TÍTULO ANTIGO",
                "tags": ["a", "b"],
                "description": self.description,
                "category_id": "20",
                "privacy_status": "public",
                "duration_seconds": 600,
            }

    prepared = prepare_links_only(
        "abcdefghijk", channel_id="UC1", client=Client("Abertura.\n\nCorpo."), workdir=tmp_path
    )
    package = prepared["package"]
    assert package["title"] == "TÍTULO ANTIGO" and package["tags"] == ["a", "b"]
    assert has_links(package["description"]) and package["report"]["scope"] == "links"

    import pytest

    with pytest.raises(OptimizeError):
        prepare_links_only(
            "abcdefghijk",
            channel_id="UC1",
            client=Client(package["description"]),
            workdir=tmp_path,
        )
