"""Official direct publishers for the owner's personal gaming profiles.

The module deliberately exposes one small, normalized interface to the social
workflow.  It never discovers an account by e-mail or by a broad account list:
the configured account IDs are allow-listed and checked before every write.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import httpx


class SocialPublishError(RuntimeError):
    """A destination refused or could not complete a publication."""


class TikTokAuditRequiredError(SocialPublishError):
    """TikTok public posting is disabled until the app has passed review."""


class DirectSocialPublisher:
    """Publish Reels and TikToks using the platforms' official APIs."""

    def __init__(self, accounts, tokens, http: httpx.Client | None = None):
        self.accounts = accounts
        self.tokens = tokens
        self.http = http or httpx.Client(timeout=45)
        self.meta_version = os.getenv("META_GRAPH_API_VERSION", "v24.0")

    def verify_profile(self, network: str, account: dict) -> None:
        if network == "instagram":
            payload = self._request(
                "GET",
                f"https://graph.facebook.com/{self.meta_version}/{account['id']}",
                params={"fields": "id,username", "access_token": self.tokens[network]},
            )
            if str(payload.get("id")) != str(account["id"]):
                raise SocialPublishError(
                    "A conta do Instagram não corresponde ao perfil autorizado."
                )
            self._assert_handle(network, account, payload.get("username"))
            return
        if network == "tiktok":
            payload = self._request(
                "GET",
                "https://open.tiktokapis.com/v2/user/info/",
                params={"fields": "open_id,display_name"},
                headers=self._tiktok_headers(),
            ).get("data", {})
            if str(payload.get("open_id")) != str(account["id"]):
                raise SocialPublishError("A conta do TikTok não corresponde ao perfil autorizado.")
            self._assert_handle(network, account, payload.get("display_name"))
            return
        raise ValueError(f"Rede não suportada: {network}")

    def instagram_inventory(self, account: dict, now):
        """Published media alone cannot prove manual schedules or pending posts."""
        raise SocialPublishError(
            "Inventario completo do Instagram indisponivel (publicados, agendados e pendentes)."
        )

    def publish(self, item: dict, instagram_video_url: str | None = None) -> str:
        if item["network"] == "instagram":
            return self._publish_instagram(item, instagram_video_url)
        if item["network"] == "tiktok":
            return self._publish_tiktok(item)
        raise ValueError(f"Rede não suportada: {item['network']}")

    def read(self, item: dict) -> dict:
        if item["network"] == "instagram":
            return self._read_instagram(item)
        if item["network"] == "tiktok":
            return self._read_tiktok(item)
        raise ValueError(f"Rede não suportada: {item['network']}")

    def _publish_instagram(self, item: dict, video_url: str | None) -> str:
        data = {
            "media_type": "REELS",
            "caption": item["caption"],
            "share_to_feed": "true",
            "access_token": self.tokens["instagram"],
        }
        if video_url:
            data["video_url"] = video_url
        else:
            # No delivery bucket: the MP4 goes straight to Meta (resumable upload).
            data["upload_type"] = "resumable"
        created = self._request(
            "POST",
            f"https://graph.facebook.com/{self.meta_version}/{item['account']}/media",
            data=data,
        )
        container = created.get("id")
        if not container:
            raise SocialPublishError("O Instagram não devolveu o contêiner do Reel.")
        if not video_url:
            self._upload_instagram_file(
                created.get("uri")
                or f"https://rupload.facebook.com/ig-api-upload/{self.meta_version}/{container}",
                Path(item["asset"]),
            )

        # Meta processes the container asynchronously.  The scheduler will retry
        # the same authorized package if it is not ready yet, never create another.
        return f"container:{container}"

    def _upload_instagram_file(self, upload_url: str, source: Path) -> None:
        payload = source.read_bytes()
        try:
            response = self.http.post(
                upload_url,
                content=payload,
                headers={
                    "Authorization": f"OAuth {self.tokens['instagram']}",
                    "offset": "0",
                    "file_size": str(len(payload)),
                },
                timeout=httpx.Timeout(300, connect=30),
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SocialPublishError("Falha ao enviar o MP4 diretamente ao Instagram.") from exc
        if body.get("success") is not True:
            raise SocialPublishError("O Instagram não confirmou o recebimento do MP4.")

    def _publish_tiktok(self, item: dict) -> str:
        if os.getenv("TIKTOK_PUBLIC_PUBLISHING_AUDITED", "").strip().lower() != "true":
            raise TikTokAuditRequiredError(
                "O app TikTok ainda não foi aprovado para posts públicos."
            )
        source = Path(item["asset"])
        size = source.stat().st_size
        init = self._request(
            "POST",
            "https://open.tiktokapis.com/v2/post/publish/video/init/",
            headers=self._tiktok_headers(),
            json={
                "post_info": {
                    "title": item["caption"],
                    "privacy_level": "PUBLIC_TO_EVERYONE",
                    "disable_duet": False,
                    "disable_stitch": False,
                    "disable_comment": False,
                    "video_cover_timestamp_ms": item["cover_ms"],
                },
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": size,
                    "chunk_size": size,
                    "total_chunk_count": 1,
                },
            },
        ).get("data", {})
        publish_id, upload_url = init.get("publish_id"), init.get("upload_url")
        if not publish_id or not upload_url:
            raise SocialPublishError("O TikTok não devolveu os dados de upload.")
        try:
            with source.open("rb") as stream:
                response = self.http.put(
                    upload_url,
                    content=stream,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Range": f"bytes 0-{size - 1}/{size}",
                    },
                )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise SocialPublishError("Falha ao enviar o MP4 diretamente ao TikTok.") from exc
        return f"publish:{publish_id}"

    def read_guarded_instagram(self, item: dict, before_publish) -> dict:
        """Persist a promotion claim immediately before the remote mutation."""
        return self._read_instagram(item, before_publish=before_publish)

    def _read_instagram(self, item: dict, before_publish=None) -> dict:
        remote_id = item["remote_id"]
        if remote_id.startswith("container:"):
            container = remote_id.removeprefix("container:")
            status = self._request(
                "GET",
                f"https://graph.facebook.com/{self.meta_version}/{container}",
                params={"fields": "status_code,status", "access_token": self.tokens["instagram"]},
            )
            state = status.get("status_code")
            if state in {"ERROR", "EXPIRED"}:
                return {"status": "failed"}
            if state != "FINISHED":
                return {"status": "processing"}
            if before_publish is not None:
                before_publish()
            media = self._request(
                "POST",
                f"https://graph.facebook.com/{self.meta_version}/{item['account']}/media_publish",
                data={"creation_id": container, "access_token": self.tokens["instagram"]},
            ).get("id")
            if not media:
                raise SocialPublishError("O Instagram não confirmou a publicação do Reel.")
            # A media ID is an acknowledgement, not the readback.  Keep the
            # item in progress until the next poll returns its permalink.
            return {"status": "processing", "remote_id": f"media:{media}"}

        media_id = remote_id.removeprefix("media:")
        payload = self._request(
            "GET",
            f"https://graph.facebook.com/{self.meta_version}/{media_id}",
            params={
                "fields": "id,permalink,timestamp,like_count,comments_count,shares_count,saved_count,total_views_count",
                "access_token": self.tokens["instagram"],
            },
        )
        return {
            "status": "published",
            "remote_id": f"media:{media_id}",
            "externalLink": payload.get("permalink"),
            "sentAt": payload.get("timestamp"),
            "metrics": {
                "likes": payload.get("like_count"),
                "comments": payload.get("comments_count"),
                "shares": payload.get("shares_count"),
                "saves": payload.get("saved_count"),
                "views": payload.get("total_views_count"),
            },
        }

    def _read_tiktok(self, item: dict) -> dict:
        publish_id = item["remote_id"].removeprefix("publish:")
        payload = self._request(
            "POST",
            "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            headers=self._tiktok_headers(),
            json={"publish_id": publish_id},
        ).get("data", {})
        status = payload.get("status")
        if status in {"FAILED", "PUBLISH_FAILED"}:
            return {"status": "failed"}
        if status not in {"PUBLISH_COMPLETE", "PUBLISHED"}:
            return {"status": "processing"}
        video_id = payload.get("publicaly_available_post_id") or payload.get("video_id")
        if not video_id:
            # Without the video ID we cannot verify the public destination.
            return {"status": "processing"}
        video = (
            self._request(
                "POST",
                "https://open.tiktokapis.com/v2/video/query/?fields=id,share_url,create_time,view_count,like_count,comment_count,share_count",
                headers=self._tiktok_headers(),
                json={"filters": {"video_ids": [video_id]}},
            )
            .get("data", {})
            .get("videos", [{}])[0]
        )
        return {
            "status": "published",
            "externalLink": video.get("share_url"),
            "sentAt": datetime.fromtimestamp(video.get("create_time", 0), UTC).isoformat()
            if video.get("create_time")
            else datetime.now(UTC).isoformat(),
            "metrics": {
                "views": video.get("view_count"),
                "likes": video.get("like_count"),
                "comments": video.get("comment_count"),
                "shares": video.get("share_count"),
            },
        }

    def _tiktok_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.tokens['tiktok']}",
            "Content-Type": "application/json",
        }

    def _assert_handle(self, network: str, account: dict, actual: str | None) -> None:
        expected = account.get("handle", "").lstrip("@").casefold()
        if expected and actual and actual.lstrip("@").casefold() != expected:
            raise SocialPublishError(
                f"Perfil {network} indisponível ou diferente do perfil autorizado."
            )

    def _request(self, method: str, url: str, **kwargs) -> dict:
        try:
            response = self.http.request(method, url, **kwargs)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SocialPublishError("Falha na comunicação com a API da rede social.") from exc
        if not isinstance(body, dict):
            raise SocialPublishError("Resposta da rede social não é um objeto JSON.")
        error = body.get("error", {})
        if not isinstance(error, dict):
            raise SocialPublishError("Resposta de erro da rede social inválida.")
        if error.get("code") not in {None, 0}:
            raise SocialPublishError(
                "A API da rede social recusou a solicitação "
                f"(código {error.get('code')}): {str(error.get('message'))[:200]}"
            )
        return body
