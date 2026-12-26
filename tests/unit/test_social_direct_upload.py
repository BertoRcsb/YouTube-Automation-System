"""Instagram direct (resumable) upload and Instagram-only workflow wiring."""

import httpx
import pytest

from src.application.services import social_publication
from src.infrastructure.social.direct import DirectSocialPublisher, SocialPublishError

ACCOUNT = {"instagram": {"id": "1784", "handle": "gameplay_do_berto"}}


def _publisher(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return DirectSocialPublisher(ACCOUNT, {"instagram": "tok"}, http=http)


def _item(tmp_path):
    asset = tmp_path / "reel.mp4"
    asset.write_bytes(b"0123456789")
    return {"network": "instagram", "account": "1784", "caption": "oi", "asset": str(asset)}


def test_resumable_upload_sends_the_file_and_returns_the_container(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.host == "graph.facebook.com":
            return httpx.Response(
                200, json={"id": "c1", "uri": "https://rupload.facebook.com/x/c1"}
            )
        return httpx.Response(200, json={"success": True})

    remote_id = _publisher(handler).publish(_item(tmp_path), None)

    assert remote_id == "container:c1"
    create, upload = seen
    assert b"upload_type=resumable" in create.content and b"video_url" not in create.content
    assert upload.url.host == "rupload.facebook.com"
    assert upload.headers["offset"] == "0" and upload.headers["file_size"] == "10"
    assert upload.headers["authorization"] == "OAuth tok"
    assert upload.content == b"0123456789"


def test_signed_url_path_is_unchanged(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "c2"})

    assert _publisher(handler).publish(_item(tmp_path), "https://signed/url") == "container:c2"
    assert len(seen) == 1 and b"video_url" in seen[0].content


def test_unconfirmed_upload_is_rejected(tmp_path):
    def handler(request):
        if request.url.host == "graph.facebook.com":
            return httpx.Response(200, json={"id": "c3"})
        return httpx.Response(200, json={"success": False})

    with pytest.raises(SocialPublishError):
        _publisher(handler).publish(_item(tmp_path), None)


def test_workflow_only_uses_configured_networks(tmp_path):
    workflow = social_publication.SocialPublication(tmp_path, object(), None, ACCOUNT)

    assert workflow.networks == ("instagram",)
