from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


class WorkflowSpecError(ValueError):
    pass


class WorkflowSpecCompiler:
    def compile(self, path: str | Path) -> tuple[dict[str, Any], str]:
        source = Path(path).read_bytes()
        try:
            spec = json.loads(source)
        except json.JSONDecodeError as exc:
            raise WorkflowSpecError("Workflow spec must be valid YAML-compatible JSON") from exc
        stages = spec.get("stages")
        if not isinstance(stages, list) or not stages:
            raise WorkflowSpecError("Workflow spec requires stages")
        ids = [stage.get("id") for stage in stages]
        if len(ids) != len(set(ids)) or any(not item for item in ids):
            raise WorkflowSpecError("Stage ids must be unique and non-empty")
        known = set(ids)
        for stage in stages:
            deps = stage.get("depends_on", [])
            if any(dep not in known for dep in deps):
                raise WorkflowSpecError(f"Unknown dependency in {stage['id']}")
        self._assert_acyclic(stages)
        return spec, hashlib.sha256(source).hexdigest()

    @staticmethod
    def _assert_acyclic(stages: list[dict[str, Any]]) -> None:
        graph = {stage["id"]: set(stage.get("depends_on", [])) for stage in stages}
        resolved: set[str] = set()
        while graph:
            ready = {node for node, deps in graph.items() if deps <= resolved}
            if not ready:
                raise WorkflowSpecError("Workflow spec contains a dependency cycle")
            resolved.update(ready)
            for node in ready:
                graph.pop(node)
