from __future__ import annotations

import logging

from langgraph.graph import END, StateGraph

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


def build_unified_gmail_graph(
    gmail_agent,
    expenses_agent,
    llm_client,
    settings,
):
    """Keep graph routing local; Gmail I/O uses the injected adapter."""
    graph = StateGraph(GmailState)

    graph.add_node(
        "fetch",
        create_fetch_node(gmail_agent),
    )
    graph.add_node(
        "classify",
        create_classify_node(llm_client),
    )
    graph.add_node(
        "download",
        create_download_node(gmail_agent, settings),
    )
    graph.add_node(
        "generate",
        create_generate_node(
            settings,
            gmail_agent,
            llm_client,
        ),
    )
    graph.add_node(
        "process",
        create_process_node(expenses_agent),
    )
    graph.add_node(
        "unimportant",
        create_unimportant_node(gmail_agent),
    )
    graph.add_node(
        "keep",
        create_keep_node(),
    )
    graph.add_node("collect", collect_results)

    graph.set_entry_point("fetch")
    graph.add_edge("fetch", "classify")
    graph.add_edge("classify", "download")
    graph.add_edge("download", "generate")
    graph.add_edge("generate", "process")
    graph.add_edge("process", "unimportant")
    graph.add_edge("unimportant", "keep")
    graph.add_edge("keep", "collect")
    graph.add_edge("collect", END)

    return graph.compile()