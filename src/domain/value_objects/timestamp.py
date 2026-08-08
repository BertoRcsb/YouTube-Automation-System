class Timestamp:
    def __init__(self, milliseconds: int):
        if milliseconds < 0:
            raise ValueError("Timestamp cannot be negative")
        self._milliseconds = milliseconds

    @property
    def milliseconds(self) -> int:
        return self._milliseconds

    @property
    def seconds(self) -> float:
        return self._milliseconds / 1000.0

    def to_mmssff(self, fps: float = 30.0) -> str:
        total_seconds = self._milliseconds / 1000.0
        minutes = int(total_seconds // 60)
        seconds = int(total_seconds % 60)
        frames = int((total_seconds % 1) * fps)
        return f"{minutes:02d}:{seconds:02d}:{frames:02d}"

    def __eq__(self, other) -> bool:
        if isinstance(other, Timestamp):
            return self._milliseconds == other._milliseconds
        return False

    def __lt__(self, other) -> bool:
        if isinstance(other, Timestamp):
            return self._milliseconds < other._milliseconds
        return NotImplemented

    def __le__(self, other) -> bool:
        if isinstance(other, Timestamp):
            return self._milliseconds <= other._milliseconds
        return NotImplemented

    def __gt__(self, other) -> bool:
        if isinstance(other, Timestamp):
            return self._milliseconds > other._milliseconds
        return NotImplemented

    def __ge__(self, other) -> bool:
        if isinstance(other, Timestamp):
            return self._milliseconds >= other._milliseconds
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._milliseconds)

    def __repr__(self) -> str:
        return f"Timestamp({self._milliseconds}ms)"
