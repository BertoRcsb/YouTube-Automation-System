"""Real YouTube Studio automation via Windows UI Automation (P0.2 fix).

Replaces the old `src.infrastructure.youtube.studio_editor` module, which
talked to a Playwright `page` object nothing in this codebase ever created,
through selectors (`ytcp-endscreen-*`, `ytcp-card-*`, `ytcp-comment-input`)
that were never checked against the real Studio DOM. That module could not
operate; it only looked like it could.

`UiaBridge` (`uia_bridge.py`) drives the owner's already-logged-in Edge
window from WSL via `powershell.exe` and Windows UI Automation -- the same
mechanism used, by hand, in one-off `/tmp` scripts on 2026-11-20 to read
real Studio state (Shorts tab, restrictions, privacy, game title). This
package makes that mechanism permanent and versioned instead of living in
`/tmp`. `StudioSurface` (`studio_surface.py`) exposes only the operations
whose element names were actually confirmed against the live Studio UI;
everything else fails closed.
"""
