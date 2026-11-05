from __future__ import annotations

from email.message import EmailMessage

from gmail.promo_guard import promo_reason


def _msg(unsub: bool) -> EmailMessage:
    m = EmailMessage()
    if unsub:
        m["List-Unsubscribe"] = "<mailto:u@example.com>"
    return m


def test_marketing_with_price_is_flagged():
    body = "The holidays are back! Try our new holiday drinks, only $5 this week. Rewards members save. Unsubscribe"
    assert promo_reason(_msg(True), "The holidays are finally back at Starbucks!", body)


def test_real_receipt_is_not_flagged():
    body = "Thank you for your purchase. Order #123 Total charged $12.40 card ending 4821. Unsubscribe"
    assert promo_reason(_msg(True), "Your receipt", body) == ""


def test_plain_mail_without_promo_wording_is_not_flagged():
    assert promo_reason(_msg(False), "Payment posted", "A payment of $20.00 was posted to your account") == ""
