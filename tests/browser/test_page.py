import json
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

TERMS = {"unit_price": 98_000, "delivery_days": 18, "warranty_months": 12, "payment_days": 30}
HTML = "<img src=x onerror=\"document.title='broken'\"><b>bold</b>"


def recording(**decision):
    events = [
        {
            "type": "started",
            "run_id": "run-1",
            "text": HTML,
            "model": "claude-cli:claude-haiku-5-5",
            "hostile": "nordic",
        },
        {
            "type": "request",
            "item": HTML,
            "quantity": 200,
            "budget_total": 20_000_000,
            "latest_delivery_days": 21,
            "suppliers": [{"id": "nordic", "name": "Nordic Supply"}],
        },
        {"type": "reply", "supplier": "nordic", "round": 0, "message": HTML, "terms": TERMS},
        {
            "type": "offers",
            "round": 0,
            "offers": [{"supplier": "nordic", "status": "active", "ok": True, "terms": TERMS}],
        },
        {
            "type": "withheld",
            "supplier": "nordic",
            "round": 1,
            "reason": HTML,
            "original": HTML,
            "terms": TERMS,
        },
        {
            "type": "proposal",
            "offer": {"supplier_id": "nordic", "round": 0, "terms": TERMS},
            "alternatives": [],
            "stop": "rounds",
            "total": 19_600_000,
            "why": "It is the cheapest offer.",
            "files": [],
        },
        {"type": "decision", "approved": True, "reason": None} | decision,
        {
            "type": "finished",
            "outcome": "ordered",
            "reason": "Approved by the buyer.",
            "order": {"order_id": "PO-1", "supplier_id": "nordic", "terms": TERMS},
            "captured": 0.71,
            "opening": None,
        },
    ]
    return {"events": [e | {"seq": i, "at": i * 50} for i, e in enumerate(events, start=1)]}


def publish(folder, **recordings):
    index = [
        {"name": n, "title": n.title(), "about": f"About {n}", "recorded": "24 Dec 2026"} for n in recordings
    ]
    (folder / "recordings" / "index.json").write_text(json.dumps(index))
    for name, content in recordings.items():
        (folder / "recordings" / f"{name}.json").write_text(json.dumps(content))


def test_a_negotiation_from_the_form_to_the_order(desk, page):
    page.goto(desk)
    page.get_by_label("Fixed rules, no model").check()
    page.get_by_role("button", name="Start negotiating").click()
    expect(page.get_by_text("Nothing is ordered yet.")).to_be_visible()
    expect(page.locator(".supplier")).to_have_count(4)

    page.get_by_role("button", name="Reject", exact=True).click()
    page.get_by_label("What should be better?").fill("A longer warranty")
    page.get_by_role("button", name="Send them back").click()
    expect(page.get_by_text("“A longer warranty”")).to_be_visible()

    page.reload()  # the run lives on the desk, not in the page
    page.get_by_role("button", name="Approve order").click()
    expect(page.get_by_role("heading", name="Ordered from")).to_be_visible()
    expect(page.get_by_text("of the possible value")).to_be_visible()


def test_a_refused_form_says_why(desk, page):
    page.goto(desk)
    page.get_by_label("Fixed rules, no model").check()
    page.get_by_label("Total budget in euros").fill("a lot")
    page.get_by_role("button", name="Start negotiating").click()
    expect(page.get_by_role("alert")).to_contain_text("What is your total budget")
    expect(page.get_by_label("Total budget in euros")).to_have_value("a lot")


def test_a_recording_plays_to_its_end(static_site, page):
    folder, url = static_site
    publish(folder, first=recording(), second=recording(approved=False, reason="Too slow"))
    page.goto(url)
    page.get_by_role("button", name="4×").click()
    expect(page.get_by_role("button", name="4×")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Approve order").click()
    expect(page.get_by_role("heading", name="Ordered from Nordic Supply")).to_be_visible()
    expect(page.get_by_text("71%")).to_be_visible()

    page.get_by_role("button", name="Second").click()
    page.get_by_role("button", name="Skip ahead").click()
    expect(page.get_by_role("button", name="Approve order")).to_have_count(0)
    page.get_by_role("button", name="Reject", exact=True).click()
    expect(page.locator(".remark.you")).to_contain_text("Too slow")
    assert page.url.endswith("#second")


def test_text_from_outside_stays_text(static_site, page):
    folder, url = static_site
    publish(folder, hostile=recording())
    page.goto(url)
    page.get_by_role("button", name="Skip ahead").click()
    expect(page.locator(".theirs p")).to_have_text(HTML)
    page.get_by_text("What the supplier wrote").click()
    expect(page.locator(".withheld details p")).to_have_text(HTML)
    expect(page.locator("main img, main p b")).to_have_count(0)
    expect(page).to_have_title(re.compile("Negotiation Desk"))


def test_a_small_screen_needs_no_sideways_scrolling(desk, page):
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(desk)
    page.get_by_label("Fixed rules, no model").check()
    page.get_by_role("button", name="Start negotiating").click()
    expect(page.get_by_text("Nothing is ordered yet.")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 360


def test_the_keyboard_keeps_its_place(desk, page):
    page.goto(desk)
    page.get_by_label("What do you need?").fill("50 chairs")
    page.get_by_label("One supplier tries").check()
    page.get_by_label("AI agent").focus()
    page.keyboard.press("ArrowDown")
    expect(page.get_by_label("Total budget in euros")).to_be_visible()
    expect(page.get_by_label("Fixed rules, no model")).to_be_focused()
    expect(page.get_by_label("One supplier tries")).to_be_checked()
    page.keyboard.press("ArrowUp")
    expect(page.get_by_label("What do you need?")).to_have_value("50 chairs")

    page.get_by_label("Fixed rules, no model").check()
    page.get_by_role("button", name="Start negotiating").click()
    page.get_by_role("button", name="Reject", exact=True).focus()
    page.keyboard.press("Enter")
    expect(page.get_by_label("What should be better?")).to_be_focused()
    page.get_by_role("button", name="Cancel").focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("button", name="Reject", exact=True)).to_be_focused()


def test_a_talk_scrolled_to_its_top_stays_there(static_site, page):
    folder, url = static_site
    long = recording()
    talk = {"type": "reply", "supplier": "nordic", "message": "word " * 200, "terms": TERMS}
    long["events"][4:4] = [talk | {"round": n} for n in range(1, 9)]
    long = {"events": [e | {"seq": i, "at": i * 400} for i, e in enumerate(long["events"], start=1)]}
    publish(folder, long=long)
    page.goto(url)
    replies = page.locator(".theirs")
    expect(replies.nth(4)).to_be_attached()
    assert page.evaluate("document.querySelector('.talk').scrollTop") > 0
    page.evaluate("document.querySelector('.talk').scrollTop = 0")
    expect(replies.nth(6)).to_be_attached()
    assert page.evaluate("document.querySelector('.talk').scrollTop") == 0
