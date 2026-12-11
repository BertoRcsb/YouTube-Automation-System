"""T08 — VOD is opt-in only, authorized by an explicit OwnerOrder.

Per 00_LEIA_PRIMEIRO_PLANO_MESTRE.md: "Definir include_vod=false em todo
fluxo de live" and "Criar VOD somente por `vod automate SOURCE`, com
objetivo, fonte e política definidos na ordem." `OwnerOrder.include_vod`
already defaults to `False` (T02), so any live-flow caller that never
constructs an order with `include_vod=True` can never trigger VOD — this
module is the single, explicit gate that enforces that at the VOD
entrypoint itself (fail-closed, never implicit).

Full VOD production (content analysis, research, YouTubeMaxOptimizer,
changeset, gateway) is NOT reimplemented here — the existing `vod_commands`
CLI group already covers that pipeline. This module only adds the missing
authorization gate so a future single `vod automate SOURCE` entrypoint (or
the existing CLI, once migrated in T10) can refuse to run without an
explicit, VOD-authorizing order.
"""

from __future__ import annotations

from src.domain.value_objects.owner_order import OwnerOrder


class VodNotAuthorizedError(RuntimeError):
    """Raised when VOD production/publication is attempted without an
    OwnerOrder that explicitly authorizes it.
    """


def assert_vod_authorized(order: OwnerOrder) -> None:
    """Fail-closed gate: VOD may only proceed when the order explicitly
    opts in (`include_vod=True`) AND authorizes the `publish` operation.

    A live-flow OwnerOrder (include_vod defaults to False) can never pass
    this gate, so VOD can never be produced implicitly as a side effect of
    a live run.
    """
    if not order.include_vod:
        raise VodNotAuthorizedError(
            "OwnerOrder does not set include_vod=True; VOD is opt-in only"
        )
    if "publish" not in order.operations:
        raise VodNotAuthorizedError(
            "OwnerOrder does not authorize the 'publish' operation required for VOD"
        )
