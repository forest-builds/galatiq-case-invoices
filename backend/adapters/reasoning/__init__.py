"""Factory for ReasoningPort adapters (AD-5). main.py calls
get_reasoning_port() -- it never imports adapters/reasoning/grok.py or
offline.py directly.
"""

from __future__ import annotations

import os

from backend.core.ports import ReasoningPort


def get_reasoning_port(force_offline: bool = False) -> ReasoningPort:
    """Returns the online Grok adapter if XAI_API_KEY is set in the
    environment and force_offline is False; otherwise returns the
    deterministic offline adapter.
    """
    if not force_offline and os.environ.get("XAI_API_KEY"):
        from backend.adapters.reasoning.grok import GrokReasoningAdapter

        return GrokReasoningAdapter()

    from backend.adapters.reasoning.offline import OfflineReasoningAdapter

    return OfflineReasoningAdapter()


__all__ = ["get_reasoning_port"]
