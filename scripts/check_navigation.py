"""Probe the native navigation app in Chromium using the optional Playwright package.

Start Streamlit with tests/browser/navigation_app.py, then pass its URL here.
"""

from __future__ import annotations

import argparse
import re

from playwright.sync_api import expect, sync_playwright


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="URL of the running navigation app")
    parser.add_argument("--legacy", action="store_true", help="Probe Streamlit 1.40 controls")
    parser.add_argument("--replay-url", help="URL of the running offline example app")
    parser.add_argument("--chromium", help="Path to an installed Chromium executable")
    options = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=options.chromium, args=["--no-sandbox"]
        )
        for mode, label in (("replacement", "Current"), ("conditional", "Closed")):
            preview = browser.new_page()
            preview.goto(f"{options.url}?preview={mode}")
            old = preview.get_by_role("button", name="Old", exact=True)
            extra = preview.get_by_text("Obsolete", exact=True)
            expect(old).to_be_disabled()
            expect(extra).to_be_visible()
            current = preview.get_by_text(label, exact=True)
            expect(current).to_be_visible()
            expect(old).to_have_count(0, timeout=1000)
            expect(extra).to_have_count(0, timeout=1000)
            done = preview.get_by_text("Producer finished", exact=True)
            expect(done).to_have_count(0)
            expect(done).to_be_visible()
            expect(current).to_have_count(1)
            expect(old).to_have_count(0)
            expect(extra).to_have_count(0)
            preview.close()

        page = browser.new_page(viewport={"width": 1280, "height": 1000})
        guide_url = "http://127.0.0.1:1/guide"
        page.context.route(guide_url, lambda route: route.fulfill(body="Hub guide"))
        page.route(
            "http://127.0.0.1:1/loading-bay.svg",
            lambda route: route.fulfill(
                content_type="image/svg+xml",
                body='<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>',
            ),
        )
        page.goto(options.url)
        settled = page.get_by_text(re.compile(r"^Navigation run \d+$"))
        settled.wait_for()

        def rerun(action) -> None:
            before = settled.inner_text()
            action()
            expect(settled).not_to_have_text(before, timeout=15_000)

        canvas = page.get_by_test_id("data-grid-canvas")
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        assert box is not None
        page.mouse.dblclick(box["x"] + 20, box["y"] + 45)
        page.locator("textarea").fill("Unsaved")
        page.locator("textarea").press("Enter")
        save = page.get_by_role("button", name="Save Changes")
        expect(save).to_be_visible()

        if options.legacy:
            second = page.get_by_role("radio", name="Second tab")
            rerun(lambda: second.press("Space"))
            expect(second).to_be_checked()
        else:
            second = page.get_by_role("tab", name="Second tab")
            first = page.get_by_role("tab", name="First tab")
            first.focus()
            first.press("ArrowRight")
            rerun(lambda: second.press("Enter"))
            expect(second).to_have_attribute("aria-selected", "true")
        note = page.get_by_role("textbox", name="note", exact=True)
        note.fill("Keep my note")
        rerun(lambda: note.press("Tab"))

        accordion = (
            page.get_by_role("checkbox", name="Existing details")
            if options.legacy
            else page.get_by_test_id("stExpander")
            .filter(has_text="Existing details")
            .locator("summary")
        )
        rerun(lambda: accordion.press("Space" if options.legacy else "Enter"))
        details = page.get_by_text("Visible details", exact=True)
        expect(details).to_be_visible()

        rerun(page.get_by_role("button", name="Resolve siblings").click)
        expect(page.get_by_text("Late sibling", exact=True)).to_be_visible()
        # A preview must not leave a second copy in the final layout.
        expect(details).to_have_count(1)
        expect(details).to_be_visible()
        expect(note).to_be_visible()
        expect(note).to_have_value("Keep my note")
        if options.legacy:
            expect(second).to_be_checked()
        else:
            expect(second).to_have_attribute("aria-selected", "true")
        expect(save).to_be_visible()
        save.click()
        expect(page.get_by_text("Saved item: Unsaved", exact=True)).to_be_visible()
        expect(page.get_by_role("img", name="Shipment loading bay")).to_be_visible()
        expect(page.get_by_text("Guide events: 0", exact=True)).to_be_visible()
        if options.legacy:
            dispatch = page.get_by_role("button", name="Open shipment guide")
            rerun(lambda: dispatch.press("Enter"))
            expect(page.get_by_text("Guide events: 1", exact=True)).to_be_visible()
            link = page.get_by_role("link", name="Open link")
        else:
            link = page.get_by_role("link", name="Open shipment guide")
        with page.expect_popup() as opened:
            link.press("Enter")
        expect(opened.value).to_have_url(guide_url)
        expect(opened.value.get_by_text("Hub guide")).to_be_visible()
        opened.value.close()
        expect(page.get_by_text("Guide events: 1", exact=True)).to_be_visible()
        expect(page.get_by_text(guide_url, exact=True)).to_be_visible()

        opener = page.get_by_role("button", name="Open shipment details")
        opener.press("Enter")
        dialog = page.get_by_role("dialog", name="dialog" if options.legacy else "Shipment details")
        expect(dialog.get_by_text("Shipment details", exact=True)).to_be_visible()
        contact = dialog.get_by_role("textbox", name="Contact")
        expect(contact).to_be_visible()
        contact.focus()
        for _ in range(4):
            page.keyboard.press("Tab")
            expect(dialog.locator(":focus")).to_have_count(1)
        if options.legacy:
            dialog.get_by_role("button", name="Close dialog", exact=True).press("Enter")
        else:
            expect(dialog.get_by_role("button", name="Close", exact=True)).to_have_count(1)
            page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(page.get_by_text("Dialog state closed", exact=True)).to_be_visible()
        buttons = page.get_by_role("button", name="Delete", exact=True)
        expect(buttons).to_have_count(5)
        styles = buttons.evaluate_all("""nodes => nodes.map(node => ({
            height: node.getBoundingClientRect().height,
            background: getComputedStyle(node).backgroundColor
        }))""")
        xs, small, medium, large, danger = styles
        assert xs["height"] < small["height"] < medium["height"] < large["height"], styles
        assert large["height"] == danger["height"], styles
        assert all(item["background"] == large["background"] for item in styles[:4]), styles
        assert danger["background"] != large["background"], styles
        buttons.last.focus()
        expect(buttons.last).to_be_focused()
        buttons.last.press("Enter")
        expect(page.get_by_text("Delete events: 1", exact=True)).to_be_visible()

        page.get_by_role("button", name="Start timed query").press("Enter")
        refreshed = page.get_by_text(re.compile(r"^Refresh count: (?:[3-9]|[1-9]\d+)$"))
        expect(refreshed).to_be_visible(timeout=20_000)
        expect(page.get_by_text("Guide events: 1", exact=True)).to_be_visible()
        assert not page.get_by_test_id("stException").count()
        print("Navigation, editor, image, dialog and timed queries passed. One URL event received.")

        if options.replay_url:
            replay = browser.new_page()
            replay.goto(options.replay_url)
            expect(replay.get_by_text("Hub Shipments", exact=True)).to_be_visible()
            selector = replay.get_by_role("combobox", name=re.compile(r"\bregion$"))
            expect(replay.get_by_text("Hubs: 3", exact=True)).to_be_visible(timeout=15_000)
            expect(selector).to_be_enabled()
            recording = replay.get_by_role("combobox", name="Recording")
            recording.press("ArrowDown")
            recording.fill("Fulfillment and handoff")
            expect(replay.get_by_role("option")).to_have_count(1)
            expect(
                replay.get_by_role("option", name=re.compile("Fulfillment and handoff"))
            ).to_be_visible()
            recording.press("Enter")
            reset = replay.get_by_role("button", name="Reset region")
            expect(reset).to_be_disabled()
            save = replay.get_by_role("button", name="Save handoff")
            expect(replay.get_by_text("1284", exact=True)).to_be_visible(timeout=15_000)
            expect(save).to_have_count(1)
            expect(save).to_be_enabled()
            expect(reset).to_have_count(1)
            expect(reset).to_be_enabled()
            expect(selector).to_have_count(1)
            expect(selector).to_be_enabled()
            expect(replay.get_by_text("✓ report · Complete", exact=True)).to_be_visible()
            # Let the chart mount before opening the keyboard-driven menu.
            trend = replay.get_by_role("tabpanel", name="Volume trend")
            expect(trend.get_by_role("img")).to_be_visible()
            selector.scroll_into_view_if_needed()
            selector.focus()
            expect(selector).to_be_focused()
            selector.press("ArrowDown")
            expect(replay.get_by_role("option")).to_have_count(3)
            selector.press_sequentially("Coastal")
            expect(replay.get_by_role("option")).to_have_count(1)
            expect(replay.get_by_role("option", name="Coastal")).to_be_visible()
            selector.press("Enter")
            expect(replay.get_by_text("856", exact=True)).to_be_visible(timeout=15_000)
            # Streamlit may retain the previous form until the rerun finishes.
            expect(replay.get_by_text("1284", exact=True)).to_have_count(0)
            note = replay.get_by_role("textbox", name="Handoff note")
            expect(note).to_have_count(1)
            expect(note).to_be_enabled()
            note.fill("Check the Portland backlog.")
            note.press("Control+Enter")
            expect(replay.get_by_text("Handoff note: This field is required")).to_have_count(0)
            save.press("Enter")
            saved = replay.get_by_text("Coastal · Check the Portland backlog.", exact=True)
            expect(saved).to_have_count(1)
            expect(note).to_have_value("")
            expect(save).to_have_count(1)
            assert not replay.get_by_test_id("stException").count()
            print("Offline replay enabled one set of controls and saved one coastal handoff.")


if __name__ == "__main__":
    main()
