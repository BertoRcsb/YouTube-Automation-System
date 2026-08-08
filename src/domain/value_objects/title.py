class Title:
    MIN_LENGTH = 5
    MAX_LENGTH = 100

    def __init__(self, value: str):
        if not isinstance(value, str):
            raise TypeError("Title must be a string")
        stripped = value.strip()
        if len(stripped) < self.MIN_LENGTH:
            raise ValueError(f"Title must be at least {self.MIN_LENGTH} characters")
        if len(stripped) > self.MAX_LENGTH:
            raise ValueError(f"Title must be at most {self.MAX_LENGTH} characters")
        self._value = stripped

    @property
    def value(self) -> str:
        return self._value

    def __str__(self) -> str:
        return self._value

    def __eq__(self, other) -> bool:
        if isinstance(other, Title):
            return self._value == other._value
        return False

    def __hash__(self) -> int:
        return hash(self._value)

    def __repr__(self) -> str:
        return f"Title({self._value!r})"
