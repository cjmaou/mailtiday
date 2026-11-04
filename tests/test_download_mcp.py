import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]


def load_download_module():
    gmail_package = types.ModuleType("gmail")
    gmail_package.__path__ = [
        str(ROOT / "gmail")
    ]
    sys.modules["gmail"] = gmail_package

    state_module = types.ModuleType(
        "gmail.state"
    )
    state_module.GmailState = dict
    sys.modules["gmail.state"] = state_module

    helpers_module = types.ModuleType(
        "gmail.helpers"
    )
    helpers_module.download_attachments = Mock(
        return_value=[]
    )
    helpers_module.mark_email_read = Mock(
        return_value=True
    )
    sys.modules[
        "gmail.helpers"
    ] = helpers_module

    spec = importlib.util.spec_from_file_location(
        "gmail.download",
        ROOT / "gmail" / "download.py",
    )
    module = importlib.util.module_from_spec(
        spec
    )
    sys.modules["gmail.download"] = module
    spec.loader.exec_module(module)

    return module, helpers_module


class McpDownloadNodeTests(unittest.TestCase):
    def setUp(self):
        self.module, self.helpers = (
            load_download_module()
        )
        self.temp_dir = (
            tempfile.TemporaryDirectory()
        )
        self.receipts_dir = Path(
            self.temp_dir.name
        )
        self.agent = types.SimpleNamespace(
            service=Mock()
        )
        self.settings = types.SimpleNamespace(
            receipts_dir=self.receipts_dir
        )
        self.node = (
            self.module.create_download_node(
                self.agent,
                self.settings,
            )
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_item(
        self,
        msg_id="42",
        filename="receipt.pdf",
    ):
        message = types.SimpleNamespace(
            mcp_attachments=[
                {
                    "index": 0,
                    "filename": filename,
                }
            ]
        )

        return {
            "action": "download",
            "has_attachment": True,
            "id": msg_id,
            "msg": message,
        }

    def test_saves_actual_mcp_attachment_bytes_and_marks_read(self):
        self.agent.service.get_attachment.return_value = {
            "filename": "receipt.pdf",
            "data": b"%PDF-1.7 receipt",
        }

        result = self.node(
            {
                "classified": [
                    self.make_item()
                ]
            }
        )

        path = Path(
            result["receipt_paths"][0]
        )

        self.assertEqual(
            path.parent,
            self.receipts_dir,
        )
        self.assertEqual(
            path.read_bytes(),
            b"%PDF-1.7 receipt",
        )
        self.agent.service.get_attachment.assert_called_once_with(
            "42",
            0,
        )
        self.helpers.mark_email_read.assert_called_once()

    def test_sanitizes_traversal_filename(self):
        self.agent.service.get_attachment.return_value = {
            "filename": "../../outside.txt",
            "data": b"safe",
        }

        result = self.node(
            {
                "classified": [
                    self.make_item(
                        filename="../../outside.txt"
                    )
                ]
            }
        )

        path = Path(
            result["receipt_paths"][0]
        )

        self.assertEqual(
            path.parent,
            self.receipts_dir,
        )
        self.assertEqual(
            path.name,
            "outside.txt",
        )
        self.assertFalse(
            (
                self.receipts_dir.parent
                / "outside.txt"
            ).exists()
        )

    def test_uses_unique_name_when_file_already_exists(self):
        existing_file = (
            self.receipts_dir
            / "receipt.pdf"
        )
        existing_file.write_bytes(
            b"existing"
        )

        self.agent.service.get_attachment.return_value = {
            "filename": "receipt.pdf",
            "data": b"new",
        }

        result = self.node(
            {
                "classified": [
                    self.make_item()
                ]
            }
        )

        self.assertEqual(
            Path(
                result["receipt_paths"][0]
            ).name,
            "receipt_1.pdf",
        )
        self.assertEqual(
            existing_file.read_bytes(),
            b"existing",
        )
        self.assertEqual(
            (
                self.receipts_dir
                / "receipt_1.pdf"
            ).read_bytes(),
            b"new",
        )

    def test_does_not_mark_read_if_attachment_fetch_fails(self):
        self.agent.service.get_attachment.side_effect = (
            RuntimeError("fetch failed")
        )

        result = self.node(
            {
                "classified": [
                    self.make_item()
                ]
            }
        )

        self.assertEqual(
            result["receipt_paths"],
            [],
        )
        self.helpers.mark_email_read.assert_not_called()
        self.assertEqual(
            list(
                self.receipts_dir.iterdir()
            ),
            [],
        )

    def test_skips_items_without_download_action_or_attachments(self):
        self.node(
            {
                "classified": [
                    {
                        "action": "keep",
                        "has_attachment": True,
                        "id": "1",
                    },
                    {
                        "action": "download",
                        "has_attachment": False,
                        "id": "2",
                    },
                ]
            }
        )

        self.agent.service.get_attachment.assert_not_called()
        self.helpers.mark_email_read.assert_not_called()

    def test_uses_legacy_download_helper_for_non_mcp_service(self):
        legacy_service = object()
        self.agent.service = legacy_service

        self.helpers.download_attachments.return_value = [
            "/tmp/legacy.pdf"
        ]

        result = self.node(
            {
                "classified": [
                    self.make_item()
                ]
            }
        )

        self.assertEqual(
            result["receipt_paths"],
            ["/tmp/legacy.pdf"],
        )
        self.helpers.download_attachments.assert_called_once_with(
            legacy_service,
            "42",
            self.receipts_dir,
        )
        self.helpers.mark_email_read.assert_called_once()

    def test_does_not_mark_read_when_mcp_message_has_no_attachment_metadata(self):
        item = self.make_item()
        item["msg"].mcp_attachments = []

        result = self.node(
            {
                "classified": [item]
            }
        )

        self.assertEqual(
            result["receipt_paths"],
            [],
        )
        self.agent.service.get_attachment.assert_not_called()
        self.helpers.mark_email_read.assert_not_called()


if __name__ == "__main__":
    unittest.main()