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

            page.get_by_role("button", name="Open library", exact=True).click()
            expect(page.locator(".library")).to_be_visible()
            expect(page.locator(".reading-sidebar")).to_be_visible()
            expect(page.locator(".library-stat")).to_have_count(4)
            page.get_by_role("button", name="Open Preprocessing", exact=True).click()
            expect(
                page.get_by_role("heading", level=1, name="Preprocessing", exact=True)
            ).to_be_visible()
            expect(page.locator('.reading-sidebar [aria-current="page"]')).to_have_count(1)
            page.get_by_role("button", name="Library overview", exact=True).click()
            expect(page.locator(".library")).to_be_visible()
            expect(
                page.get_by_role("button", name="Library overview", exact=True)
            ).to_have_attribute("aria-current", "page")
            expect(
                page.get_by_role("button", name="Open Preprocessing", exact=True)
            ).not_to_have_attribute("aria-current", "page")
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
    print("Dashboard rail, sidebars, navigation, responsive fallback, and active state passed")


if __name__ == "__main__":
    main()
