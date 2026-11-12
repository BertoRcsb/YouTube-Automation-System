"""
Pure validator that prevents any remote mutation if the authenticated channel
does not exactly match the expected channel by order.

Fail-closed: never permit validation with unknown/empty channels.
"""


class ChannelMismatchError(RuntimeError):
    """Raised when authenticated channel does not match expected channel."""

    pass


def assert_expected_channel(
    *, expected_channel_id: str, authenticated_channel_id: str
) -> None:
    """
    Validate that the authenticated channel matches the expected channel exactly.

    Args:
        expected_channel_id: The channel ID expected by the order.
        authenticated_channel_id: The channel ID from the current authentication.

    Raises:
        ValueError: If either channel_id is an empty string (fail-closed).
        ChannelMismatchError: If the channel IDs do not match exactly
            (case-sensitive, no normalization).

    Returns:
        None if the channel IDs are identical.
    """
    if not expected_channel_id:
        raise ValueError("expected_channel_id must not be empty")

    if not authenticated_channel_id:
        raise ValueError("authenticated_channel_id must not be empty")

    if expected_channel_id != authenticated_channel_id:
        raise ChannelMismatchError(
            f"Channel mismatch: expected={expected_channel_id}, "
            f"authenticated={authenticated_channel_id}"
        )


def assert_expected_channel_for_intent(
    *,
    expected_channel_id: str,
    authenticated_channel_id: str,
    intent_channel_id: str,
) -> None:
    """
    Validate that both the authenticated channel and the intent channel
    match the expected channel exactly.

    This prevents a PublicationIntent constructed for the wrong channel
    from being applied with a credential that happens to be correct,
    or other channel mismatches at different layers.

    Args:
        expected_channel_id: The channel ID expected by the order.
        authenticated_channel_id: The channel ID from the current authentication.
        intent_channel_id: The channel ID declared within the PublicationIntent.

    Raises:
        ValueError: If expected_channel_id or authenticated_channel_id
            is empty (fail-closed, checked in assert_expected_channel).
        ChannelMismatchError: If any of the following conditions fail:
            - authenticated_channel_id != expected_channel_id
            - intent_channel_id != expected_channel_id

    Returns:
        None if all three channel IDs are identical.
    """
    # First, validate the authenticated channel against the expected channel
    assert_expected_channel(
        expected_channel_id=expected_channel_id,
        authenticated_channel_id=authenticated_channel_id,
    )

    # Then, separately validate the intent channel against the expected channel
    if intent_channel_id != expected_channel_id:
        raise ChannelMismatchError(
            f"Intent channel mismatch: expected={expected_channel_id}, "
            f"intent={intent_channel_id}"
        )
