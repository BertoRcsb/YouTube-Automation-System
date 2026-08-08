from uuid import UUID


class VideoId:
    def __init__(self, value: UUID | str):
        if isinstance(value, str):
            value = UUID(value)
        self._value = value

    @property
    def value(self) -> UUID:
        return self._value

    def __str__(self) -> str:
        return str(self._value)

    def __eq__(self, other) -> bool:
        if isinstance(other, VideoId):
            return self._value == other._value
        return False

    def __hash__(self) -> int:
        return hash(self._value)

    def __repr__(self) -> str:
        return f"VideoId({self._value})"
