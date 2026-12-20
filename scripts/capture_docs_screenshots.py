"""Capture the README visual-tour screenshots from deterministic local fixtures."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright

from spec_workbench.board_workspace import Workspace
from spec_workbench.design import Tree
from spec_workbench.server import make_server

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "screenshots"
ASSETS = ROOT / "web" / "dist"


def chromium_path():
    system = Path("/usr/bin/chromium")
    return str(system) if system.exists() else None


def serve(tree, root, database):
    return make_server(tree, 0, ASSETS, root=root, database=database, identity="editor")


def board_fixture(database):
    workspace = Workspace(database)
    master = workspace.overview()["boards"][0]
    actor = {"id": "editor", "role": "editor", "verified": False}
    study = workspace.boards.create_board("Model validation study")
    study2 = workspace.boards.create_board("External cohort study")

    def apply(board_id, payload):
        revision = workspace.boards.get_board(board_id)["revision"] + 1
        workspace.boards.apply(board_id, actor, {"op_id": f"op-{board_id}-{revision}", **payload})

    apply(
        master["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "study1",
                "kind": "link",
                "title": "Model validation study",
                "x": 180,
                "y": 150,
                "width": 260,
                "height": 162,
                "ref": f"board:{study['id']}",
                "text": "Held-out temporal split validation",
            },
        },
    )
    apply(
        master["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "study2",
                "kind": "link",
                "title": "External cohort study",
                "x": 520,
                "y": 320,
                "width": 260,
                "height": 162,
                "ref": f"board:{study2['id']}",
                "text": "",
            },
        },
    )
    apply(
        master["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "note1",
                "kind": "note",
                "title": "Review cadence",
                "x": 180,
                "y": 420,
                "width": 240,
                "height": 142,
                "text": "Monthly design review with the clinical lead.",
            },
        },
    )
    apply(
        master["id"],
        {
            "kind": "link_add",
            "link": {"id": "l1", "from": "study1", "to": "study2", "label": "feeds"},
        },
    )
    apply(
        study["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "p-input",
                "kind": "card",
                "title": "Input and split",
                "x": 120,
                "y": 120,
                "width": 240,
                "height": 154,
                "ref": "artifact:input",
                "text": "",
            },
        },
    )
    apply(
        study["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "p-model",
                "kind": "card",
                "title": "Modeling baseline",
                "x": 470,
                "y": 120,
                "width": 240,
                "height": 154,
                "ref": "artifact:modeling",
                "text": "",
            },
        },
    )
    apply(
        study["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "p-loss",
                "kind": "card",
                "title": "Loss choices",
                "x": 470,
                "y": 360,
                "width": 240,
                "height": 154,
                "ref": "artifact:loss",
                "text": "",
            },
        },
    )
    apply(
        study["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "n-note",
                "kind": "note",
                "title": "Open question",
                "x": 120,
                "y": 360,
                "width": 240,
                "height": 154,
                "text": "Should calibration use grouped folds?",
            },
        },
    )
    apply(
        study["id"],
        {
            "kind": "item_add",
            "item": {
                "id": "d1",
                "kind": "mermaid",
                "title": "Study flow",
                "x": 800,
                "y": 140,
                "width": 300,
                "height": 210,
                "text": "flowchart LR\n  data[Data] --> fit[Fit]\n  fit --> score[Score]",
            },
        },
    )
    apply(
        study["id"],
        {
            "kind": "link_add",
            "link": {"id": "ls1", "from": "p-input", "to": "p-model", "label": "train"},
        },
    )
    apply(
        study["id"],
        {
            "kind": "link_add",
            "link": {"id": "ls2", "from": "p-model", "to": "p-loss", "label": "evaluate"},
        },
    )
    apply(
        study["id"],
        {
            "kind": "thread_add",
            "thread_id": "t1",
            "item_id": "p-model",
            "body": "Can we test a simpler prior?",
        },
    )
    board = workspace.boards.get_board(study["id"])
    review = workspace.reviews.create_review(
        board,
        {**actor, "verified": True},
        {
            "title": "Leakage boundary review",
            "objective": "Confirm the validation split keeps held-out groups separate.",
            "rationale": "Freeze the evaluation boundary before calibration begins.",
            "owner": "editor",
            "results": "Check split boundaries and confirm no group appears in both partitions.",
            "reviewers": ["reviewer"],
            "item_ids": ["p-input", "p-model", "d1"],
            "checklist": ["Split is strictly temporal."],
            "review_kind": "design",
            "expected_revision": board["revision"],
        },
    )
    return study["id"], review["id"]


def capture_reading(temporary):
    clone = temporary / "study"
    Tree(ROOT).git("clone", "--quiet", str(ROOT), str(clone))
    tree = Tree.open(clone)
    code = clone / "examples" / "study.py"
    code.write_text(
        code.read_text().replace(
            "center = fit_center(train)", "center = fit_center(train + held_out)"
        )
    )
    with (
        serve(tree, clone, temporary / "reading.sqlite3") as server,
        sync_playwright() as playwright,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = playwright.chromium.launch(
            **({"executable_path": chromium_path()} if chromium_path() else {})
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(origin + "/?view=design", wait_until="networkidle")
        page.wait_for_selector(".library-card")
        page.wait_for_timeout(1100)
        page.screenshot(path=str(SHOTS / "library-pipeline.png"))
        page.goto(origin + "/?view=design&id=preprocessing", wait_until="networkidle")
        page.wait_for_selector(".document")
        page.get_by_role("tab", name="Impact").click()
        page.wait_for_selector(".impact-card")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "impact-review.png"))
        page.goto(origin + "/?view=design&id=study-activity&mode=edit", wait_until="networkidle")
        page.wait_for_selector(".diagram svg", timeout=15000)
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "document-diagram.png"))
        architecture = clone / "docs" / "design" / "architecture.md"
        architecture.write_text(
            architecture.read_text().rstrip()
            + "\n\nKeep per-request repository reads scoped so repeated source reads"
            + " share one batch\nwithout outliving the request that opened them.\n"
        )
        page.goto(origin + "/?view=design&id=architecture", wait_until="networkidle")
        page.wait_for_selector(".document")
        page.get_by_role("tab", name="History").click()
        page.wait_for_selector(".diff-source")
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "history-diff.png"))
        browser.close()


def capture_evidence(temporary):
    root = temporary / "example"
    shutil.copytree(ROOT / "examples" / "agent-tool-routing-bench", root)
    subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "config", "user.email", "shot@example.invalid"], check=True
    )
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Shot"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "Shot fixture"], check=True)
    traces = root / ".spec-workbench" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    for item in (root / "traces").glob("*.json"):
        shutil.copy(item, traces / item.name)
    with (
        serve(Tree.open(root), root, temporary / "evidence.sqlite3") as server,
        sync_playwright() as playwright,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = playwright.chromium.launch(
            **({"executable_path": chromium_path()} if chromium_path() else {})
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(origin + "/?view=design&id=protocol", wait_until="networkidle")
        page.wait_for_selector(".document")
        page.get_by_role("tab", name="Evidence").click()
        page.wait_for_selector(".evidence-table")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "evidence.png"))
        page.set_viewport_size({"width": 1440, "height": 1258})
        page.get_by_role("tab", name="Traces").click()
        page.wait_for_timeout(400)
        page.get_by_role("button", name="Open trace").first.click()
        page.wait_for_timeout(700)
        page.screenshot(path=str(SHOTS / "traces.png"))
        browser.close()


def capture_boards(temporary):
    study_id, review_id = board_fixture(temporary / "boards.sqlite3")
    with (
        serve(Tree.open(ROOT), ROOT, temporary / "boards.sqlite3") as server,
        sync_playwright() as playwright,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = playwright.chromium.launch(
            **({"executable_path": chromium_path()} if chromium_path() else {})
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(origin + "/", wait_until="networkidle")
        page.wait_for_selector(".board-card")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "masterboard.png"))
        page.goto(origin + f"/?board={study_id}&review={review_id}", wait_until="networkidle")
        page.wait_for_selector(".review-detail")
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "study-board-review.png"))
        browser.close()


def main():
    with TemporaryDirectory(prefix="spec-shots-") as folder:
        temporary = Path(folder)
        capture_reading(temporary)
        capture_evidence(temporary)
        capture_boards(temporary)
    print(f"Updated screenshots in {SHOTS}")


if __name__ == "__main__":
    main()
