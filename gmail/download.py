from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Dict, List

from .state import GmailState
from .helpers import download_attachments

logger = logging.getLogger(__name__)


def create_download_node(gmail_agent, settings):
    """Download attachment bytes using the injected Gmail service."""
    receipts_dir = Path(settings.receipts_dir)
    receipts_dir.mkdir(parents=True, exist_ok=True)

    def _download_client_attachments(
        service,
        msg_id: str,
        message,
    ) -> List[str]:
        get_attachment = getattr(service, "get_attachment", None)

        if not callable(get_attachment):
            return download_attachments(service, msg_id, receipts_dir)

        attachments = getattr(message, "attachment_parts", [])
        paths: List[str] = []

        for attachment in attachments:
            downloaded = service.get_attachment(
                msg_id,
                int(attachment["index"]),
            )

            safe_name = Path(str(downloaded["filename"])).name
            safe_name = (
                re.sub(r"[\x00-\x1f\x7f]", "_", safe_name).strip(" .")
                or "attachment"
            )

            destination = receipts_dir / safe_name
            stem, suffix = destination.stem, destination.suffix
            counter = 1

            while True:
                try:
                    with destination.open("xb") as file_obj:
                        file_obj.write(downloaded["data"])
                    break
                except FileExistsError:
                    destination = (
                        receipts_dir / f"{stem}_{counter}{suffix}"
                    )
                    counter += 1

            paths.append(str(destination))
            logger.debug(
                "Downloaded attachment: %s",
                destination.name,
            )

        return paths

    def download_receipts(state: GmailState) -> Dict:
        logger.debug("gmail.download: downloading attachments")
        paths = []

        for item in state.get("classified", []):
            if item.get("action") != "download":
                continue

            if not item.get("has_attachment"):
                continue

            try:
                downloaded = _download_client_attachments(
                    gmail_agent.service,
                    item["id"],
                    item.get("msg"),
                )
            except Exception:
                logger.exception(
                    "Failed to download attachments for message %s",
                    item.get("id"),
                )
                continue

            if downloaded:
                paths.extend(downloaded)
                # Mailbox mutation is intentionally left to gmail.action.

        logger.debug("Downloaded %d attachments", len(paths))
        return {"receipt_paths": paths}

    return download_receipts