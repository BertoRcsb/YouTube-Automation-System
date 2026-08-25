from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class CapabilityRouter:
    providers: dict[str, Callable[..., Any]] = field(default_factory=dict)

    def register(self, capability: str, provider: Callable[..., Any]) -> None:
        self.providers[capability] = provider

    def resolve(self, capability: str) -> Callable[..., Any]:
        if capability not in self.providers:
            raise KeyError(f"No provider registered for capability {capability}")
        return self.providers[capability]

    async def call(self, capability: str, /, *args: Any, **kwargs: Any) -> Any:
        provider = self.resolve(capability)
        result = provider(*args, **kwargs)
        if hasattr(result, "__await__"):
            return await result
        return result

