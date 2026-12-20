"""Exercise the canvas and a pinned review against two real browser sessions."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from test_board_integration import background

from spec_workbench.board_workspace import Workspace
from spec_workbench.server import make_server

ASSETS = Path.cwd() / "web" / "dist"


def chromium_path():
    configured = os.environ.get("SPEC_CHROMIUM_PATH")
    if configured:
        return configured
    system = Path("/usr/bin/chromium")
    return str(system) if system.exists() else None


def select_board(page, origin):
    page.goto(origin)
    expect(page.get_by_role("heading", name="Masterboard", exact=True)).to_be_visible()
    page.get_by_role("button", name="Select Cross-validation study", exact=True).hover()
    page.get_by_role("button", name="Open board", exact=True).click()
    expect(page.get_by_role("heading", name="Cross-validation study")).to_be_visible()


def save_title(page, title):
    page.get_by_label("Item title").fill(title)
    page.get_by_role("button", name="Save item").click()
    expect(page.get_by_role("button", name=f"Select {title}", exact=True)).to_be_visible()


def verify():
    with TemporaryDirectory(prefix="spec-board-browser-") as directory:
        root = Path(directory)
        database = root / "boards.sqlite3"
        workspace = Workspace(database)
        master = workspace.overview()["boards"][0]
        study = workspace.boards.create_board("Cross-validation study")
        workspace.boards.apply(
            master["id"],
            {"id": "editor", "role": "editor", "verified": False},
            {
                "op_id": "link-study",
                "kind": "item_add",
                "item": {
                    "id": "study",
                    "kind": "link",
                    "title": "Cross-validation study",
                    "x": 120,
                    "y": 100,
                    "ref": f"board:{study['id']}",
                },
            },
        )
        author_server = make_server(
            None, 0, ASSETS, root=root, database=database, identity="editor"
        )
        peer_server = make_server(None, 0, ASSETS, root=root, database=database, identity="peer")
        with (
            background(author_server) as author_url,
            background(peer_server) as peer_url,
            sync_playwright() as driver,
        ):
            executable = chromium_path()
            browser = driver.chromium.launch(
                **({"executable_path": executable} if executable else {})
            )
            editor = browser.new_page(viewport={"width": 1450, "height": 960})
            reviewer = browser.new_page(viewport={"width": 1450, "height": 960})
            select_board(editor, author_url)
            select_board(reviewer, peer_url)

            editor.get_by_role("button", name="Add item", exact=True).click()
            editor.get_by_role("menuitem", name="Add note", exact=True).click()
            expect(reviewer.get_by_role("button", name="Select Note", exact=True)).to_be_visible()
            save_title(editor, "Grouped split")
            reviewer.get_by_role("button", name="Select Grouped split", exact=True).press("Enter")
            reviewer.get_by_label("Item title").fill("My proposed title")
            save_title(editor, "Frozen grouped split")
            reviewer.get_by_role("button", name="Save item").click()
            expect(
                reviewer.get_by_role("button", name="Apply my edit to current version")
            ).to_be_visible()
            expect(reviewer.get_by_label("Item title")).to_have_value("My proposed title")
            reviewer.get_by_role("button", name="Keep current board").click()

            editor.get_by_role("button", name="Close details").click()
            handle = editor.get_by_role("button", name="Select Frozen grouped split", exact=True)
            bounds = handle.bounding_box()
            revision = workspace.boards.get_board(study["id"])["revision"]
            editor.mouse.move(bounds["x"] + 30, bounds["y"] + 18)
            editor.mouse.down()
            editor.mouse.move(bounds["x"] - 200, bounds["y"] - 60, steps=6)
            editor.mouse.up()
            expect(editor.get_by_text(f"Revision {revision + 1}", exact=True)).to_be_visible()
            assert handle.bounding_box()["x"] < bounds["x"] - 100
            editor.get_by_role("button", name="Add item", exact=True).click()
            editor.get_by_role("menuitem", name="Add mermaid", exact=True).click()
            expect(editor.locator(".board-mermaid-card svg")).to_be_visible()
            editor.get_by_role("button", name="Close details").click()
            editor.get_by_role("radio", name="Connect", exact=True).click()
            # Connectors render on the canvas now, so drive the pointer gesture
            # between handles and assert the persisted link instead of a wires path.
            frozen = editor.get_by_role("button", name="Select Frozen grouped split", exact=True)
            mermaid = editor.get_by_role("button", name="Select Mermaid", exact=True)
            frozen_box = frozen.bounding_box()
            mermaid_box = mermaid.bounding_box()
            assert frozen_box and mermaid_box
            editor.mouse.move(
                frozen_box["x"] + frozen_box["width"] / 2,
                frozen_box["y"] + frozen_box["height"] / 2,
            )
            editor.mouse.down()
            editor.mouse.move(
                mermaid_box["x"] + mermaid_box["width"] / 2,
                mermaid_box["y"] + mermaid_box["height"] / 2,
                steps=10,
            )
            editor.mouse.up()

            def linked():
                live_board = workspace.boards.get_board(study["id"])
                ids = {item["title"]: item["id"] for item in live_board["items"]}
                return any(
                    link["from"] == ids["Frozen grouped split"] and link["to"] == ids["Mermaid"]
                    for link in live_board["links"]
                )

            for _ in range(50):
                if linked():
                    break
                editor.wait_for_timeout(100)
            assert linked(), "connect gesture did not persist a link"
            editor.get_by_role("radio", name="Select", exact=True).click()

            editor.get_by_role("button", name="Design review", exact=True).click()
            editor.get_by_role("button", name="New design review", exact=True).click()
            editor.get_by_label("Review title").fill("Group isolation")
            editor.get_by_label("Objective", exact=True).fill("Hold out complete groups")
            editor.get_by_label("Reviewer IDs").fill("peer")
            editor.get_by_label("Verification plan").fill("Verify disjoint group identifiers")
            editor.get_by_role("checkbox", name="Frozen grouped split").click()
            editor.get_by_role("button", name="Pin and open review").click()
            expect(editor.get_by_role("button", name="Group isolation · Open")).to_be_visible()
            browser_state = workspace.reviews.list_reviews(study["id"])[0]
            live = workspace.boards.get_board(study["id"])
            note = next(item for item in live["items"] if item["kind"] == "note")
            workspace.boards.apply(
                study["id"],
                {"id": "peer", "role": "member", "verified": False},
                {
                    "op_id": "after-snapshot",
                    "kind": "thread_add",
                    "thread_id": "post-snapshot",
                    "body": "This comment arrived after pinning",
                    "item_id": note["id"],
                },
            )
            read_back = workspace.reviews.get_review(browser_state["id"])
            assert read_back["digest"] == browser_state["digest"]
            assert (
                read_back["snapshot"]["board"]["revision"]
                < workspace.boards.get_board(study["id"])["revision"]
            )
            reviewer.get_by_role("button", name="Design review", exact=True).click()
            reviewer.get_by_role("button", name="Group isolation · Open").click()
            for check in read_back["snapshot"]["checklist"]:
                reviewer.get_by_role("button", name=f"Pass {check['label']}", exact=True).click()
            reviewer.get_by_role("button", name="Approve pinned review").click()
            reviewer.get_by_role("alertdialog").get_by_role(
                "button", name="Approve", exact=True
            ).click()
            expect(
                reviewer.get_by_role("button", name="Group isolation · Approved")
            ).to_be_visible()
            export = editor.request.get(
                author_url + f"/api/reviews/{browser_state['id']}/export"
            ).json()
            assert export["digest"] == browser_state["digest"]
            assert export["status"] == "approved"
            assert export["approvals"][0]["actor"]["id"] == "peer"
            assert "This comment arrived after pinning" not in json.dumps(export)
            browser.close()
    print("Canvas, two-client edits, conflict recovery, Mermaid, links, and pinned review passed")


if __name__ == "__main__":
    verify()
