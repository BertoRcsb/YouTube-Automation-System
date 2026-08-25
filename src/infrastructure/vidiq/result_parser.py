from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ParsedToolResult:
    """Normalized MCP tool result.

    ``data`` is the best structured interpretation available;
    ``raw`` preserves the original payload for evidence/auditing.
    """

    tool: str
    is_error: bool
    data: Any = None
    text: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "is_error": self.is_error,
            "data": self.data,
            "text": self.text,
            "raw": self.raw,
        }


def parse_tool_result(tool: str, result: Any) -> ParsedToolResult:
    """Normalize an MCP ``CallToolResult`` into a typed internal model.

    Preference order:
    1. ``structuredContent`` when the server provides it.
    2. TextContent items that parse as JSON.
    3. Plain text.
    """
    is_error = bool(getattr(result, "isError", None) or getattr(result, "is_error", None))
    structured = getattr(result, "structuredContent", None)
    if structured is None:
        structured = getattr(result, "structured_content", None)

    texts: list[str] = []
    raw_content: list[dict[str, Any]] = []
    for item in getattr(result, "content", None) or []:
        item_type = getattr(item, "type", None)
        entry: dict[str, Any] = {"type": item_type}
        text = getattr(item, "text", None)
        if text is not None:
            entry["text"] = text
            if item_type == "text":
                texts.append(text)
        raw_content.append(entry)

    text_blob = "\n".join(texts) if texts else None

    data: Any = None
    if structured is not None:
        data = structured
    elif text_blob is not None:
        data = _parse_text_payload(text_blob)

    return ParsedToolResult(
        tool=tool,
        is_error=is_error,
        data=data,
        text=text_blob,
        raw={
            "structured_content": structured,
            "content": raw_content,
            "is_error": is_error,
        },
    )


def _parse_text_payload(text: str) -> Any:
    """Interpret text content conservatively: JSON when valid, else raw text."""
    stripped = text.strip()
    if stripped.startswith(("{", "[")):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            pass

    # Several vidIQ tools return a human summary followed by a labelled JSON
    # payload. Decode only a complete trailing object/array; never guess from
    # arbitrary prose fragments.
    decoder = json.JSONDecoder()
    for index, character in enumerate(stripped):
        if character not in "{[":
            continue
        try:
            value, consumed = decoder.raw_decode(stripped[index:])
        except json.JSONDecodeError:
            continue
        if not stripped[index + consumed :].strip():
            return value
    return stripped
