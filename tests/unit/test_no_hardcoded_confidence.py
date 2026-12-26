"""Test that agents do not assign hardcoded score values.

Note: hardcoded confidence is acceptable for deterministic agents.
Score fields are problematic because they are used in gate decisions,
and self-assigned scores constitute self-certification.
"""

import ast
from pathlib import Path


def test_no_hardcoded_score_in_master_agents():
    """AST scan of master_agents.py to find hardcoded score assignments.

    Confidence values are acceptable for deterministic agents.
    Score assignments in payloads are not, as they enable self-certification.
    """
    agent_file = (
        Path(__file__).parent.parent.parent / "src" / "application" / "agents" / "master_agents.py"
    )
    source = agent_file.read_text()
    tree = ast.parse(source)

    violations = []

    for node in ast.walk(tree):
        # Look for assignments like: score=85 in dict literals
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=False):
                if (isinstance(key, ast.Constant) and key.value == "score") and (
                    isinstance(value, ast.Constant) and isinstance(value.value, (int, float))
                ):
                    violations.append(
                        f"Line {node.lineno}: hardcoded score={value.value} in payload"
                    )

    assert not violations, (
        "Found hardcoded score values in agent payloads in master_agents.py:\n"
        + "\n".join(violations)
        + "\n\nAgents must not self-assign scores. Scores from gates or independent evaluators only."
    )
