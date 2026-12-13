"""T10 — ratchet against fabricated/fake-passing gates in production code.

Regression test for a real bug found and fixed in this pass: a trailing
`or True` in src/application/services/thumbnail_studio/studio.py made the
thumbnail fidelity gate always pass regardless of the real check computed
just above it ("autoaprovação de fidelidade", diagnosed in
00_LEIA_PRIMEIRO_PLANO_MESTRE.md seção 2). No existing test caught it,
because it's a code-shape problem, not a behavior one test happened to
exercise — hence a static (grep-based) architectural check instead of
relying on scenario coverage.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]

# `... or True` at the end of an expression always short-circuits the whole
# expression to True regardless of everything before it — exactly the
# "autoaprovação" shape the plan prohibits in gates. Anchored to end-of-line
# (ignoring trailing brackets) so it does NOT match a `True` that is itself
# compared against (e.g. "x is not True or other_condition"), where `True`
# is a comparison operand, not the trailing fallback of the whole `or`.
_OR_TRUE_PATTERN = re.compile(r"(?<!\w)or\s+True\s*[)\]]*\s*(?::)?\s*$")

# A handful of files legitimately contain "or True" in a docstring/comment
# explaining the bug (like this test, or the fixed line's own comment) —
# those are fine; only flag it inside actual executable boolean expressions
# would require a real parser. As a pragmatic compromise, this test scans
# all of src/ and allowlists nothing: any future "or True" in source is
# almost certainly the same bug class and should be reviewed, not silenced.
_ALLOWLIST: set[str] = set()


def test_no_unconditional_or_true_in_src() -> None:
    offenders: list[str] = []
    for path in (ROOT / "src").rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel in _ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            code = line.split("#", 1)[0]
            if _OR_TRUE_PATTERN.search(code):
                offenders.append(f"{rel}:{lineno}: {line.strip()}")

    assert not offenders, (
        "Found 'or True' in production code — this unconditionally short-circuits "
        "a boolean expression to True regardless of any real check, exactly the "
        "'autoaprovação' bug class the plan prohibits in gates:\n"
        + "\n".join(offenders)
    )
