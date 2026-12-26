from gmail.action import EmailActionExecutor


class FakeMailbox:
    def __init__(self):
        self.read_ids = []

    def mark_as_read(self, msg_id, msg=None):
        self.read_ids.append(str(msg_id))
        return True


def test_action_executor_keeps_unclear_items_unread():
    mailbox = FakeMailbox()
    executor = EmailActionExecutor(mailbox)
    item = {
        "id": "1",
        "action": "keep",
        "category": "NEEDS_REVIEW",
        "primary_category": "NEEDS_REVIEW",
        "confidence": 0.2,
        "needs_review": True,
        "msg": {"payload": {"headers": []}},
    }
    result = executor.execute([item])
    assert mailbox.read_ids == []
    assert result["kept_unread"] == 1


def test_action_executor_marks_only_allowed_read_items():
    mailbox = FakeMailbox()
    executor = EmailActionExecutor(mailbox)
    item = {
        "id": "2",
        "action": "read",
        "category": "MARKETING",
        "primary_category": "MARKETING",
        "confidence": 1.0,
        "msg": {"payload": {"headers": []}},
    }
    result = executor.execute([item])
    assert mailbox.read_ids == ["2"]
    assert item["marked_read"] is True
    assert result["marked_read"] == 1
