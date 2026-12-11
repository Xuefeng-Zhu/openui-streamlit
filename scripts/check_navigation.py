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
    options = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 1000})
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

        second = page.get_by_role("tab", name="Second tab")
        if second.count():
            first = page.get_by_role("tab", name="First tab")
            first.focus()
            first.press("ArrowRight")
            rerun(lambda: second.press("Enter"))
            expect(second).to_have_attribute("aria-selected", "true")
        else:
            rerun(page.get_by_text("Second tab", exact=True).click)
        note = page.get_by_role("textbox", name="note", exact=True)
        note.fill("Keep my note")
        rerun(lambda: note.press("Tab"))

        rerun(page.get_by_text("Existing details", exact=True).click)
        details = page.get_by_text("Visible details", exact=True)
        expect(details).to_be_visible()

        rerun(page.get_by_role("button", name="Resolve siblings").click)
        expect(page.get_by_text("Late sibling", exact=True)).to_be_visible()
        expect(details).to_be_visible()
        expect(note).to_be_visible()
        expect(note).to_have_value("Keep my note")
        if second.count():
            expect(second).to_have_attribute("aria-selected", "true")
        expect(save).to_be_visible()
        save.click()
        expect(page.get_by_text("Saved item: Unsaved", exact=True)).to_be_visible()
        expect(page.get_by_role("img", name="Shipment loading bay")).to_be_visible()
        assert not page.get_by_test_id("stException").count()
        print("Selection, accordion, text, and data editor survived streaming and reruns.")


if __name__ == "__main__":
    main()
