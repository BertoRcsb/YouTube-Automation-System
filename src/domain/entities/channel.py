from datetime import UTC, datetime
from uuid import UUID, uuid4


class Channel:
    def __init__(
        self,
        youtube_channel_id: str,
        name: str,
        description: str | None = None,
        entity_id: UUID | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ):
        self.id = entity_id or uuid4()
        self.youtube_channel_id = youtube_channel_id
        self.name = name
        self.description = description
        self.created_at = created_at or datetime.now(UTC)
        self.updated_at = updated_at or datetime.now(UTC)

    def update_name(self, name: str) -> None:
        if not name or not name.strip():
            raise ValueError("Channel name cannot be empty")
        self.name = name.strip()
        self.updated_at = datetime.now(UTC)

    def update_description(self, description: str | None) -> None:
        self.description = description
        self.updated_at = datetime.now(UTC)

    def __eq__(self, other) -> bool:
        if isinstance(other, Channel):
            return self.id == other.id
        return False

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return f"Channel(id={self.id}, youtube_channel_id={self.youtube_channel_id}, name={self.name!r})"
