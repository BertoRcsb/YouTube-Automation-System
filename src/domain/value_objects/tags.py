class Tags:
    MAX_TAGS = 30
    MAX_TAG_LENGTH = 30

    def __init__(self, tags: list[str]):
        if not isinstance(tags, list):
            raise TypeError("Tags must be a list")
        if len(tags) > self.MAX_TAGS:
            raise ValueError(f"Maximum {self.MAX_TAGS} tags allowed")

        validated = []
        for tag in tags:
            if not isinstance(tag, str):
                raise TypeError("Each tag must be a string")
            stripped = tag.strip()
            if not stripped:
                continue
            if len(stripped) > self.MAX_TAG_LENGTH:
                raise ValueError(f"Tag must be at most {self.MAX_TAG_LENGTH} characters")
            validated.append(stripped.lower())

        self._tags = list(set(validated))

    @property
    def values(self) -> list[str]:
        return self._tags.copy()

    def __iter__(self):
        return iter(self._tags)

    def __len__(self) -> int:
        return len(self._tags)

    def __eq__(self, other) -> bool:
        if isinstance(other, Tags):
            return set(self._tags) == set(other._tags)
        return False

    def __hash__(self) -> int:
        return hash(frozenset(self._tags))

    def __repr__(self) -> str:
        return f"Tags({self._tags!r})"
