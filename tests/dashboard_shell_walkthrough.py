"""Exercise the dashboard-inspired rail, sidebars, and mobile fallback."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from spec_workbench.board_workspace import Workspace
from spec_workbench.design import Tree
from spec_workbench.server import make_server

ASSETS = Path.cwd() / "web" / "dist"
STUDY = "Validation study"


def chromium_path():
    configured = os.environ.get("SPEC_CHROMIUM_PATH")
    if configured:
        return configured
    system = Path("/usr/bin/chromium")
    return str(system) if system.exists() else None


def main():
    with TemporaryDirectory(prefix="spec-shell-browser-") as directory:
        root = Path(directory)
        database = root / "boards.sqlite3"
        workspace = Workspace(database)
        master = workspace.overview()["boards"][0]
        study = workspace.boards.create_board(STUDY)
        workspace.boards.apply(
            master["id"],
            {"id": "editor", "role": "editor", "verified": False},
            {
                "op_id": "link-study",
                "kind": "item_add",
                "item": {
                    "id": "study-link",
                    "kind": "link",
                    "title": STUDY,
                    "x": 120,
                    "y": 100,
                    "ref": f"board:{study['id']}",
                },
            },
        )
        workspace.boards.apply(
            study["id"],
            {"id": "editor", "role": "editor", "verified": False},
            {
                "op_id": "study-note",
                "kind": "item_add",
                "item": {
                    "id": "note",
                    "kind": "note",
                    "title": "Temporal split",
                    "x": 80,
                    "y": 100,
                },
            },
        )
        with (
            make_server(
                Tree.open(Path.cwd()),
                0,
                ASSETS,
                root=Path.cwd(),
                database=database,
                identity="editor",
            ) as server,
            sync_playwright() as p,
        ):
            Thread(target=server.serve_forever, daemon=True).start()
            origin = f"http://127.0.0.1:{server.server_port}"
            browser = p.chromium.launch(
                **({"executable_path": chromium_path()} if chromium_path() else {})
            )
            errors = []
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on(
                "console",
                lambda message: errors.append(message.text) if message.type == "error" else None,
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(origin)
            expect(page.get_by_role("heading", name="Masterboard", exact=True)).to_be_visible()
            expect(page.locator(".app-rail")).to_be_visible()
            expect(page.locator(".board-sidebar")).to_be_visible()
            page.get_by_role("button", name=f"Open board {STUDY}", exact=True).click()
            expect(page.get_by_role("heading", name=STUDY, exact=True)).to_be_visible()
            assert f"board={study['id']}" in page.url
            page.reload()
            expect(page.get_by_role("heading", name=STUDY, exact=True)).to_be_visible()

            expect(page.locator(".board-minimap")).to_be_visible()
            expect(page.locator(".board-view-options")).to_be_visible()
            canvas = page.get_by_label("Board canvas")
            canvas.focus()
            page.keyboard.press("h")
            expect(page.get_by_role("radio", name="Pan", exact=True)).to_be_checked()
            page.keyboard.press("v")
            expect(page.get_by_role("radio", name="Select", exact=True)).to_be_checked()
            snap = page.get_by_role("button", name="Snap to grid", exact=True)
            expect(snap).to_have_attribute("aria-pressed", "true")
            snap.click()
            expect(snap).to_have_attribute("aria-pressed", "false")
            snap.click()

            card = page.get_by_role("button", name="Select Temporal split", exact=True)
            card.click()
            page.get_by_role("button", name="Close details", exact=True).click()
            bounds = card.bounding_box()
            assert bounds
            page.mouse.move(bounds["x"] - 30, bounds["y"] - 30)
            page.mouse.down()
            page.mouse.move(
                bounds["x"] + bounds["width"] + 30,
                bounds["y"] + bounds["height"] + 30,
                steps=5,
            )
            page.mouse.up()
            expect(page.locator('.board-card[data-selected="true"]')).to_have_count(1)
            expect(page.get_by_role("toolbar", name="Selection actions")).to_contain_text(
                "1 selected"
            )
            page.get_by_role("button", name="Duplicate", exact=True).click()
            expect(
                page.get_by_role("button", name="Select Temporal split copy", exact=True)
            ).to_be_visible()
            page.keyboard.press("Control+f")
            find = page.get_by_role("search", name="Find on board", exact=True)
            expect(find).to_be_visible()
            find.get_by_label("Find item on board").fill("copy")
            find.get_by_role("button", name="Go to Temporal split copy", exact=True).click()
            expect(find).not_to_be_visible()

            before = page.locator(".board-world").evaluate("e => e.style.transform")
            mini = page.locator(".board-minimap").bounding_box()
            assert mini
            page.mouse.click(mini["x"] + mini["width"] * 0.2, mini["y"] + mini["height"] * 0.3)
            page.wait_for_function(
                "before => document.querySelector('.board-world').style.transform !== before",
                arg=before,
            )
            canvas_box = canvas.bounding_box()
            assert canvas_box
            center_x = canvas_box["x"] + canvas_box["width"] * 0.7
            center_y = canvas_box["y"] + canvas_box["height"] * 0.55
            before = page.locator(".board-world").evaluate("e => e.style.transform")
            page.mouse.move(center_x, center_y)
            page.mouse.wheel(0, 120)
            page.wait_for_function(
                "before => document.querySelector('.board-world').style.transform !== before",
                arg=before,
            )
            zoom = page.get_by_label("Zoom level")
            zoom_before = zoom.inner_text()
            page.keyboard.down("Control")
            page.mouse.wheel(0, -180)
            page.keyboard.up("Control")
            expect(zoom).not_to_have_text(zoom_before)

            page.get_by_role("button", name="Open library", exact=True).click()
            expect(page.locator(".library")).to_be_visible()
            expect(page.locator(".reading-sidebar")).to_be_visible()
            expect(page.locator(".library-stat")).to_have_count(4)
            page.get_by_role("button", name="Open Preprocessing", exact=True).click()
            expect(
                page.get_by_role("heading", level=1, name="Preprocessing", exact=True)
            ).to_be_visible()
            expect(page.locator('.reading-sidebar [aria-current="page"]')).to_have_count(1)

            page.get_by_role("radio", name="Edit", exact=True).click()
            source = page.get_by_label("Design source")
            source.fill("# Preprocessing\n\nDirty draft\n")
            page.get_by_role("button", name="Open library", exact=True).click()
            expect(page.get_by_role("alert")).to_contain_text("Save the draft or use Discard draft")
            assert "id=preprocessing" in page.url
            expect(source).to_have_value("# Preprocessing\n\nDirty draft\n")
            page.get_by_role("button", name="Discard draft", exact=True).click()
            expect(page.get_by_role("button", name="Discard draft", exact=True)).to_be_disabled()
            expect(page.get_by_label("Design source")).to_be_visible()
            expect(page.locator(".error")).to_have_count(0)
            page.get_by_role("button", name="Open library", exact=True).click()
            expect(page.locator(".library")).to_be_visible()
            expect(
                page.get_by_role("button", name="Library overview", exact=True)
            ).to_have_attribute("aria-current", "page")
            expect(
                page.get_by_role("button", name="Open Preprocessing", exact=True)
            ).not_to_have_attribute("aria-current", "page")

            page.keyboard.press("Control+k")
            palette = page.get_by_role("dialog", name="Search workspace")
            expect(palette).to_be_visible()
            palette.get_by_role("combobox", name="Search workspace").fill("Preprocessing")
            page.locator('[data-slot="command-item"]').filter(
                has_text="Preprocessing"
            ).first.click()
            expect(
                page.get_by_role("heading", level=1, name="Preprocessing", exact=True)
            ).to_be_visible()

            page.get_by_role("button", name="Search workspace", exact=True).click()
            palette = page.get_by_role("dialog", name="Search workspace")
            palette.get_by_role("combobox", name="Search workspace").fill(STUDY)
            page.locator('[data-slot="command-item"]').filter(has_text=STUDY).first.click()
            expect(page.get_by_role("heading", name=STUDY, exact=True)).to_be_visible()
            expect(
                page.get_by_role("button", name=f"Open board {STUDY}", exact=True)
            ).to_have_attribute("aria-current", "page")

            page.goto(origin + "/?view=design&id=architecture")
            expect(
                page.get_by_role("heading", level=1, name="Architecture", exact=True)
            ).to_be_visible()
            page.get_by_role("tab", name="Impact", exact=True).click()
            expect(page.get_by_role("tab", name="Impact", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            assert "tab=impact" in page.url
            page.reload()
            expect(page.get_by_role("tab", name="Impact", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            page.get_by_role("tab", name="Design", exact=True).click()
            assert "tab=" not in page.url
            page.get_by_role("button", name="Open library", exact=True).click()
            expect(page.locator(".library")).to_be_visible()
            expect(page.locator(".library-stat")).to_have_count(4)
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

            page.set_viewport_size({"width": 1024, "height": 800})
            page.goto(origin + "/?view=design&id=architecture")
            expect(
                page.get_by_role("heading", level=1, name="Architecture", exact=True)
            ).to_be_visible()
            expect(page.locator(".app-rail")).to_be_visible()
            expect(page.locator(".reading-sidebar")).not_to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(origin + f"/?board={study['id']}")
            expect(page.locator(".app-rail")).not_to_be_visible()
            expect(page.locator(".board-sidebar")).not_to_be_visible()
            expect(page.locator(".board-navigation-main")).to_be_visible()
            expect(page.get_by_role("list", name="Board items")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            page.goto(origin + "/?view=design")
            expect(page.locator(".library")).to_be_visible()
            expect(page.locator(".app-rail")).not_to_be_visible()
            expect(page.locator(".reading-sidebar")).not_to_be_visible()
            expect(page.locator(".library-search-wrap")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            assert not errors, errors
            browser.close()
    print(
        "Dashboard rail, sidebars, command palette, guard, tabs, "
        "responsive fallback, and active state passed"
    )


if __name__ == "__main__":
    main()
