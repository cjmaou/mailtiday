# ai_agent/agents/gmail/graph.py

"""LangGraph builder for unified Gmail processing."""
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


def build_unified_gmail_graph(gmail_agent, expenses_agent, llm_client, settings):
    """Build the complete unified Gmail processing graph.
    
    Linear pipeline: all action nodes run sequentially after classify,
    allowing mixed batches to be handled correctly.
    """
    
    # ─── DEBUG: Check LLM client ──────────────────────────────────────────
    logger.info(f"📤 build_unified_gmail_graph received llm_client: {type(llm_client).__name__}")
    logger.info(f"   Has generate method: {hasattr(llm_client, 'generate')}")
    
    if llm_client is None:
        logger.error("❌ build_unified_gmail_graph: llm_client is None!")
        raise ValueError("llm_client must be provided")
    
    if not hasattr(llm_client, 'generate'):
        logger.error(f"❌ build_unified_gmail_graph: llm_client has no 'generate' method!")
        logger.info(f"   Available methods: {[m for m in dir(llm_client) if not m.startswith('_')]}")
        raise AttributeError("llm_client must have a 'generate' method")
    
    # Also check if it's the right LLMClient from utils
    if hasattr(llm_client, 'base_url'):
        logger.info(f"   LLM base_url: {llm_client.base_url}")
    if hasattr(llm_client, 'model'):
        logger.info(f"   LLM model: {llm_client.model}")
    # ─── End debug ──────────────────────────────────────────────────────────
    
    g = StateGraph(GmailState)
    
    # Add all nodes
    g.add_node("fetch", create_fetch_node(gmail_agent))
    g.add_node("classify", create_classify_node(llm_client))
    g.add_node("download", create_download_node(gmail_agent, settings))
    g.add_node("generate", create_generate_node(settings, gmail_agent, llm_client))
    g.add_node("process", create_process_node(expenses_agent))
    g.add_node("unimportant", create_unimportant_node(gmail_agent))
    g.add_node("keep", create_keep_node())
    g.add_node("collect", collect_results)
    
    # Define edges (linear pipeline)
    g.set_entry_point("fetch")
    g.add_edge("fetch", "classify")
    g.add_edge("classify", "download")
    g.add_edge("download", "generate")
    g.add_edge("generate", "process")
    g.add_edge("process", "unimportant")
    g.add_edge("unimportant", "keep")
    g.add_edge("keep", "collect")
    g.add_edge("collect", END)
    
    logger.info("✅ Unified Gmail graph built successfully")
    
    return g.compile()