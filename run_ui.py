#!/usr/bin/env python
from __future__ import annotations
"""Run the UI server (optional, on-demand)."""

import sys
import os
from pathlib import Path

from utils.env_loader import load_project_env  # noqa: F401

# Setup logging
import logging
from gmail.settings import get_settings
from utils.privacy import install_privacy_filter

settings = get_settings()
log_file = settings.log_file
log_file.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(log_file, mode='a', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)

install_privacy_filter()
logger = logging.getLogger(__name__)


def main():
    print("=" * 60)
    print("🖥️ GMAIL AGENT UI")
    print("=" * 60)
    logger.info(f"📁 Base directory: {settings.base_dir}")
    
    try:
        from ui.ui_server import get_ui_server
        server = get_ui_server()
        print(f"🌐 UI Server: http://{server.host}:{server.port}")
        print("   Press Ctrl+C to stop")
        print("")
        # FIXED: Removed open_browser=True since self.auto_open handles this inside run()
        server.run()
    except ImportError as e:
        logger.error(f"❌ Failed to import UI: {e}")
        print("   Install dependencies: pip install fastapi uvicorn")
        return 1
    except Exception as e:
        logger.error(f"❌ Failed to start UI: {e}")
        return 1
    
    return 0


if __name__ == "__main__":
    sys.exit(main())