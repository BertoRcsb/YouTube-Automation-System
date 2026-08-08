class SeoScore:
    MIN_SCORE = 0.0
    MAX_SCORE = 100.0

    def __init__(self, value: float):
        if not isinstance(value, (int, float)):
            raise TypeError("SeoScore must be a number")
        if not (self.MIN_SCORE <= value <= self.MAX_SCORE):
            raise ValueError(f"SeoScore must be between {self.MIN_SCORE} and {self.MAX_SCORE}")
        self._value = float(value)

    @property
    def value(self) -> float:
        return self._value

    @property
    def percentage(self) -> str:
        return f"{self._value:.1f}%"

    def __eq__(self, other) -> bool:
        if isinstance(other, SeoScore):
            return self._value == other._value
        return False

    def __lt__(self, other) -> bool:
        if isinstance(other, SeoScore):
            return self._value < other._value
        return NotImplemented

    def __le__(self, other) -> bool:
        if isinstance(other, SeoScore):
            return self._value <= other._value
        return NotImplemented

    def __gt__(self, other) -> bool:
        if isinstance(other, SeoScore):
            return self._value > other._value
        return NotImplemented

    def __ge__(self, other) -> bool:
        if isinstance(other, SeoScore):
            return self._value >= other._value
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._value)

    def __repr__(self) -> str:
        return f"SeoScore({self._value})"

    def __str__(self) -> str:
        return self.percentage
