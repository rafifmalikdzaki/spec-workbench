"""Exercise the static product landing page in a real browser."""

from __future__ import annotations

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

DOCS = Path(__file__).resolve().parents[1] / "docs"


def chromium_path():
    configured = os.environ.get("SPEC_CHROMIUM_PATH")
    if configured:
        return configured
    system = Path("/usr/bin/chromium")
    return str(system) if system.exists() else None


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def main():
    handler = partial(QuietHandler, directory=str(DOCS))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}/"
    errors: list[str] = []
    failed: list[str] = []
    try:
        with sync_playwright() as playwright:
            executable = chromium_path()
            browser = playwright.chromium.launch(
                **({"executable_path": executable} if executable else {})
            )
            context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                permissions=["clipboard-read", "clipboard-write"],
            )
            page = context.new_page()
            page.on(
                "console",
                lambda message: errors.append(message.text) if message.type == "error" else None,
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("requestfailed", lambda request: failed.append(request.url))
            page.on(
                "response",
                lambda response: (
                    failed.append(f"{response.status} {response.url}")
                    if response.status >= 400
                    else None
                ),
            )
            page.goto(origin, wait_until="networkidle")
            expect(page).to_have_title("Spec Workbench — Research work, with a paper trail")
            expect(page.locator("h1")).to_contain_text("Research work")
            expect(page.locator("h1")).to_contain_text("paper trail")
            expect(page.locator(".product-window")).to_be_visible()

            tabs = page.get_by_role("tab")
            expect(tabs).to_have_count(5)
            board = page.get_by_role("tab", name="Board", exact=True)
            library = page.get_by_role("tab", name="Library", exact=True)
            review = page.get_by_role("tab", name="Review", exact=True)
            history = page.get_by_role("tab", name="History", exact=True)
            expect(board).to_have_attribute("aria-selected", "true")
            expect(page.locator("#panel-board")).to_be_visible()

            library.click()
            expect(library).to_have_attribute("aria-selected", "true")
            expect(page.locator("#panel-library")).to_be_visible()
            expect(page.locator("#panel-board")).to_be_hidden()
            expect(page.locator("#window-path")).to_have_text("Library")

            library.press("ArrowRight")
            expect(review).to_be_focused()
            expect(review).to_have_attribute("aria-selected", "true")
            expect(page.locator("#window-path")).to_have_text("Design review")
            review.press("End")
            expect(history).to_have_attribute("aria-selected", "true")
            expect(page.locator("#panel-history")).to_be_visible()
            history.press("Home")
            expect(board).to_have_attribute("aria-selected", "true")
            expect(page.locator("#panel-board")).to_be_visible()

            copy = page.get_by_role("button", name="Copy install command", exact=True)
            copy.click()
            expect(copy).to_have_text("Copied")
            expect(copy).to_have_attribute("data-copied", "true")
            assert page.evaluate("navigator.clipboard.readText()") == (
                "uv tool install git+https://github.com/rafifmalikdzaki/spec-workbench"
            )

            faq = page.locator(".faq-item").first
            faq.locator("summary").click()
            expect(faq).to_have_attribute("open", "")
            page.get_by_role("navigation", name="Primary").get_by_role(
                "link", name="Quick start", exact=True
            ).click()
            expect(page).to_have_url(origin + "#start")
            expect(page.locator("#start-title")).to_be_in_viewport()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            assert not errors, errors
            assert not failed, failed
            context.close()

            responsive = browser.new_context(viewport={"width": 1440, "height": 900})
            responsive_page = responsive.new_page()
            for width, height in ((1280, 900), (1024, 800), (768, 900), (390, 844), (320, 700)):
                responsive_page.set_viewport_size({"width": width, "height": height})
                responsive_page.goto(origin, wait_until="networkidle")
                expect(responsive_page.locator("h1")).to_be_visible()
                assert responsive_page.evaluate(
                    "document.documentElement.scrollWidth === window.innerWidth"
                ), f"horizontal overflow at {width}px"
                tabs = responsive_page.locator(".surface-tab")
                last = tabs.last.bounding_box()
                assert last and last["x"] >= 0 and last["x"] + last["width"] <= width
                window = responsive_page.locator(".product-window").bounding_box()
                assert window and window["width"] <= width
                has_alt = responsive_page.evaluate(
                    "Array.from(document.querySelectorAll('img')).every("
                    "img => img.hasAttribute('alt'))"
                )
                assert has_alt
            responsive.close()

            calm = browser.new_context(
                viewport={"width": 1280, "height": 900},
                reduced_motion="reduce",
            )
            calm_page = calm.new_page()
            calm_page.goto(origin, wait_until="networkidle")
            calm_page.wait_for_timeout(150)
            assert calm_page.locator(".will-reveal").count() == 0
            assert (
                calm_page.evaluate(
                    "getComputedStyle(document.querySelector('[data-reveal]')).opacity"
                )
                == "1"
            )
            calm.close()
            browser.close()
    finally:
        server.shutdown()
    print("Product page tabs, copy, anchors, responsive layout, and assets passed")


if __name__ == "__main__":
    main()
