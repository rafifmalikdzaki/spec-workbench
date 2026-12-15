import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from spec_workbench.design import Tree, impact
from spec_workbench.server import make_server

root = Path.cwd()


def chromium_path():
    configured = os.environ.get("SPEC_CHROMIUM_PATH")
    if configured:
        return configured
    system = Path("/usr/bin/chromium")
    return str(system) if system.exists() else None


with TemporaryDirectory(prefix="spec-browser-") as temp:
    clone = Path(temp) / "study"
    Tree(root).git("clone", "--quiet", str(root), str(clone))
    tree = Tree.open(clone)
    base = Tree.open(clone, "v0.1.0")
    tree.git("switch", "--detach", base.ref)
    code = clone / "examples/study.py"
    code.write_text(
        code.read_text().replace(
            "center = fit_center(train)", "center = fit_center(train + held_out)"
        )
    )
    expected = impact(base, tree)
    with make_server(tree, 0, root / "web/dist") as server, sync_playwright() as playwright:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        executable = chromium_path()
        browser = playwright.chromium.launch(
            **({"executable_path": executable} if executable else {})
        )
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.goto(f"http://127.0.0.1:{server.server_port}/?view=design")
        expect(page.get_by_role("button", name="Research protocol", exact=True)).to_be_visible()
        for title in ["Review use cases", "Review sequence", "Leakage scenario", "Study activity"]:
            page.get_by_role("button", name=title, exact=True).click()
            expect(page.locator(".diagram svg")).to_be_visible(timeout=12000)
            page.get_by_role("button", name="← Library", exact=True).click()
        page.get_by_role("button", name="Study activity", exact=True).click()
        page.get_by_role("radio", name="Edit", exact=True).click()
        source = page.get_by_label("Design source")
        source.fill("flowchart invalid !!!")
        expect(page.get_by_role("alert")).to_contain_text("Diagram preview")
        page.get_by_role("button", name="Discard draft").click()
        expect(page.locator(".diagram svg")).to_be_visible()
        page.get_by_role("button", name="← Library", exact=True).click()
        page.get_by_role("button", name="Research protocol", exact=True).click()
        page.get_by_role("radio", name="Edit", exact=True).click()
        source = page.get_by_label("Design source")
        expect(source).to_be_visible()
        original = source.input_value()
        source.fill(original + "\nBrowser draft.\n")
        protocol = clone / "docs/protocol.md"
        protocol.write_text(original + "\nSimulated concurrent edit.\n")
        page.get_by_role("button", name="Save source").click()
        expect(page.get_by_role("alert")).to_have_text("Source changed. Reload before saving.")
        expect(source).to_have_value(original + "\nBrowser draft.\n")
        page.get_by_role("button", name="Discard draft").click()
        design_tab = page.get_by_role("tab", name="Design", exact=True)
        design_tab.focus()
        design_tab.press("ArrowRight")
        expect(page.get_by_role("tab", name="Impact", exact=True)).to_be_focused()
        page.get_by_role("tab", name="Impact", exact=True).click()
        expect(page.get_by_role("heading", name="Preprocessing", exact=True)).to_be_visible()
        response = page.request.get(
            f"http://127.0.0.1:{server.server_port}/api/status?from=HEAD"
        ).json()
        assert response["processes"].keys() == impact(base, tree)["processes"].keys()
        assert "preprocessing" in expected["processes"]
        page.get_by_role("tab", name="Stack", exact=True).click()
        expect(page.get_by_role("heading", name="Tech stack")).to_be_visible()
        page.get_by_role("button", name="Approve checkpoint").click()
        expect(page.get_by_role("dialog")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(0)
        expect(page.get_by_role("button", name="Approve checkpoint")).to_be_focused()
        browser.close()
        server.shutdown()
        worker.join()
print("Chromium browser walkthrough passed")
