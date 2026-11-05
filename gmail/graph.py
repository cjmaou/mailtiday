from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Tuple

from .state import GmailState
from .fetch import create_fetch_node
from .classify import create_classify_node
from .download import create_download_node
from .generate import create_generate_node
from .process import create_process_node
from .unimportant import create_unimportant_node
from .keep import create_keep_node
from .collect import collect_results

logger = logging.getLogger(__name__)

Step = Callable[[Dict[str, Any]], Dict[str, Any]]


class GmailPipeline:
    """Runs steps in order, merging each returned dict into the state.

    Every returned key is merged (undeclared keys included). An exception in a
    step propagates to the caller, which owns error handling.
    """

    def __init__(self, steps: List[Tuple[str, Step]]):
        self.steps = list(steps)

    @property
    def step_names(self) -> List[str]:
        return [name for name, _ in self.steps]

    def invoke(self, initial_state: GmailState) -> Dict[str, Any]:
        state: Dict[str, Any] = dict(initial_state)
        for name, step in self.steps:
            update = step(state)
            if update:
                state.update(update)
            logger.debug("pipeline step %s done", name)
        return state


def build_unified_gmail_graph(
    gmail_agent,
    expenses_agent,
    llm_client,
    settings,
) -> GmailPipeline:
    """Linear fetch -> classify -> download -> generate -> process ->
    unimportant -> keep -> collect pipeline; Gmail I/O uses the injected adapter."""
    return GmailPipeline(
        [
            ("fetch", create_fetch_node(gmail_agent)),
            ("classify", create_classify_node(llm_client)),
            ("download", create_download_node(gmail_agent, settings)),
            (
                "generate",
                create_generate_node(settings, gmail_agent, llm_client),
            ),
            ("process", create_process_node(expenses_agent)),
            ("unimportant", create_unimportant_node(gmail_agent)),
            ("keep", create_keep_node()),
            ("collect", collect_results),
        ]
    )