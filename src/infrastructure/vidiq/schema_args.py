"""Tool-schema helpers shared by vidIQ providers.

Mirrors the private ``_tool_schema``/``_schema_properties``/``_schema_arguments``
methods on ``VidIQVideoUnderstandingProvider`` (standalone implementations,
built by reading that file's logic; the provider itself is left untouched to
avoid any risk to its existing test suite).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.infrastructure.vidiq.models import VidIQTool


class SchemaArgumentRequiredError(Exception):
    """Raised when a tool's schema requires an argument that was not supplied."""


def tool_schema(tools: list["VidIQTool"], tool_name: str) -> dict[str, Any]:
    """Return the discovered input_schema for ``tool_name``, or {} if not found."""
    for tool in tools:
        if tool.name == tool_name and isinstance(tool.input_schema, dict):
            return tool.input_schema
    return {}


def schema_properties(tools: list["VidIQTool"], tool_name: str) -> dict[str, Any]:
    schema = tool_schema(tools, tool_name)
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            return props
    return {}


def schema_arguments(tools: list["VidIQTool"], tool_name: str, desired: dict[str, Any]) -> dict[str, Any]:
    """Filter ``desired`` down to the keys the tool's real schema accepts.

    If the tool's schema is unknown (no properties discovered), fall back to
    passing through every non-None desired value, same as the original.
    """
    properties = schema_properties(tools, tool_name)
    if not properties:
        return {k: v for k, v in desired.items() if v is not None}

    args: dict[str, Any] = {}
    for key, value in desired.items():
        if key in properties and value is not None:
            args[key] = value

    schema = tool_schema(tools, tool_name)
    required = schema.get("required", []) if isinstance(schema, dict) else []
    for key in required:
        if key in args:
            continue
        spec = properties.get(key, {})
        if isinstance(spec, dict) and "default" in spec:
            args[key] = spec["default"]
            continue
        raise SchemaArgumentRequiredError(f"VIDIQ_SCHEMA_ARGUMENT_REQUIRED: {tool_name}.{key}")
    return args
