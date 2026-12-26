"""Private delivery storage for approved social renders.

Buffer was intentionally removed.  The filename remains temporarily so older
imports keep resolving while callers migrate to the direct publishers.
"""

from datetime import timedelta

from google.api_core.exceptions import GoogleAPIError, PreconditionFailed


class SocialMediaStorage:
    """Put approved media in a private bucket and issue short-lived signed URLs."""

    def __init__(self, bucket):
        from google.cloud.storage.client import Client

        self.bucket = Client().bucket(bucket)

    def put(self, item):
        name = item["object"]
        blob = self.bucket.blob(name)
        blob.metadata = {"sha256": item["asset_sha256"]}
        try:
            blob.upload_from_filename(
                item["asset"],
                content_type="video/mp4",
                if_generation_match=0,
            )
        except PreconditionFailed:
            self._check_blob(blob)
            if (blob.metadata or {}).get("sha256") != item["asset_sha256"]:
                raise RuntimeError("Arquivo de entrega existente tem hash diferente.") from None
        except GoogleAPIError as exc:
            raise RuntimeError("Falha ao enviar o MP4 ao bucket de entrega.") from exc
        try:
            return blob.generate_signed_url(expiration=timedelta(hours=24), method="GET")
        except GoogleAPIError as exc:
            raise RuntimeError("Falha ao criar a URL privada de entrega do MP4.") from exc

    @staticmethod
    def _check_blob(blob):
        try:
            blob.reload()
        except GoogleAPIError as exc:
            raise RuntimeError("Falha ao verificar o objeto de entrega existente.") from exc

    def remove(self, item):
        try:
            blob = self.bucket.get_blob(item["object"])
            if blob and (blob.metadata or {}).get("sha256") == item["asset_sha256"]:
                blob.delete(if_generation_match=blob.generation)
        except GoogleAPIError as exc:
            raise RuntimeError("Falha ao remover o arquivo de entrega já publicado.") from exc
