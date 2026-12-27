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


def test_starbucks_promotion_without_bulk_headers():
    msg = _msg(False)
    msg["From"] = "Starbucks <Starbucks@m.starbucks.com>"
    assert promo_reason(msg, "Red Cup Day. Tomorrow.", "Your free reusable red cup will be waiting.")


def test_starbucks_sender_does_not_override_real_receipt():
    msg = _msg(False)
    msg["From"] = "Starbucks <Starbucks@m.starbucks.com>"
    assert not promo_reason(msg, "Your receipt", "Thank you for your purchase. Rewards members save.")


def test_starbucks_display_name_does_not_identify_a_promotional_sender():
    msg = _msg(False)
    msg["From"] = "Starbucks <news@example.com>"
    assert not promo_reason(msg, "Red Cup Day", "Your free reusable red cup will be waiting.")


def test_starbucks_sender_alone_is_not_enough():
    msg = _msg(False)
    msg["From"] = "Starbucks <Starbucks@m.starbucks.com>"
    assert not promo_reason(msg, "Your account", "Your account details have changed.")
