"""Static checks for the GitHub Pages product landing page in docs/."""

from __future__ import annotations

import json
import re
import struct
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
PAGE = (DOCS / "index.html").read_text(encoding="utf-8")


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.ids: set[str] = set()
        self.headings: list[tuple[int, str, dict[str, str]]] = []
        self._heading: tuple[int, dict[str, str]] | None = None
        self._heading_text: list[str] = []
        self.json_ld: list[str] = []
        self._in_json_ld = False
        self._json_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        self.tags.append((tag, attributes))
        if "id" in attributes:
            self.ids.add(attributes["id"])
        if re.fullmatch(r"h[1-6]", tag):
            self._heading = (int(tag[1]), attributes)
            self._heading_text = []
        if tag == "script" and attributes.get("type") == "application/ld+json":
            self._in_json_ld = True
            self._json_parts = []

    def handle_endtag(self, tag: str) -> None:
        if self._heading and tag == f"h{self._heading[0]}":
            self.headings.append(
                (self._heading[0], " ".join("".join(self._heading_text).split()), self._heading[1])
            )
            self._heading = None
        if tag == "script" and self._in_json_ld:
            self.json_ld.append("".join(self._json_parts))
            self._in_json_ld = False

    def handle_data(self, data: str) -> None:
        if self._heading is not None:
            self._heading_text.append(data)
        if self._in_json_ld:
            self._json_parts.append(data)


parser = PageParser()
parser.feed(PAGE)
by_tag: dict[str, list[dict[str, str]]] = {}
for tag, attrs in parser.tags:
    by_tag.setdefault(tag, []).append(attrs)


def attr(tag: str, key: str) -> list[str]:
    return [attrs[key] for attrs in by_tag.get(tag, []) if key in attrs]


def test_document_metadata_and_structured_data_are_valid():
    assert attr("html", "lang") == ["en"]
    assert len(by_tag.get("title", [])) == 1
    meta = {
        item.get("name") or item.get("property"): item.get("content", "") for item in by_tag["meta"]
    }
    assert "Research work" in meta["og:title"] and "Spec Workbench" in meta["og:title"]
    assert "local-first" in meta["description"]
    assert meta["og:image"].endswith("/spec-workbench/social-preview.png")
    assert meta["twitter:card"] == "summary_large_image"
    assert attr("link", "rel").count("canonical") == 1
    assert any(
        item.endswith("/spec-workbench/")
        for item in attr("link", "href")
        if item.startswith("https://")
    )
    assert len(parser.json_ld) == 1
    data = json.loads(parser.json_ld[0])
    assert data["@type"] == "SoftwareApplication"
    assert data["name"] == "Spec Workbench"
    assert "MIT" in data["license"]


def test_page_structure_tabs_and_accessibility_hooks():
    assert len(by_tag.get("h1", [])) == 1
    assert parser.headings[0][0] == 1 and "Research work" in parser.headings[0][1]
    assert len(by_tag.get("main", [])) == 1 and by_tag["main"][0].get("id") == "main"
    assert any(attrs.get("href") == "#main" for attrs in by_tag["a"])
    assert {"top", "product", "board", "workflow", "trust", "start", "faq"}.issubset(parser.ids)

    tabs = [attrs for attrs in by_tag.get("button", []) if attrs.get("role") == "tab"]
    assert [attrs["aria-controls"] for attrs in tabs] == [
        "panel-board",
        "panel-library",
        "panel-review",
        "panel-impact",
        "panel-history",
    ]
    assert sum(attrs.get("aria-selected") == "true" for attrs in tabs) == 1
    for attrs in tabs:
        assert attrs["aria-controls"] in parser.ids
    panels = [attrs for attrs in by_tag["figure"] if attrs.get("role") == "tabpanel"]
    assert [attrs["id"] for attrs in panels] == [attrs["aria-controls"] for attrs in tabs]
    assert sum("hidden" not in attrs for attrs in panels) == 1

    content_images = [
        attrs for attrs in by_tag["img"] if attrs.get("src", "").startswith("screenshots/")
    ]
    assert len(content_images) == 5
    for attrs in content_images:
        assert len(attrs.get("alt", "")) > 20
        assert not attrs.get("aria-hidden")
    for attrs in by_tag["a"]:
        if attrs.get("target") == "_blank":
            assert "noreferrer" in attrs.get("rel", "")
        href = attrs.get("href", "")
        if href.startswith("#"):
            assert href[1:] in parser.ids
    assert not re.search(r"lorem ipsum|todo|tbd|example\.com", PAGE, re.IGNORECASE)


def test_local_assets_and_social_preview_exist():
    local = set()
    for attrs in parser.tags:
        for key in ("src", "href"):
            value = attrs[1].get(key, "")
            if value and not value.startswith(("http://", "https://", "#", "mailto:")):
                parsed = urlparse(value)
                if parsed.path:
                    local.add(parsed.path)
    local.update(
        {"product.css", "product.js", "favicon.svg", "mosaic.svg", "screenshots/masterboard.png"}
    )
    assert (DOCS / "robots.txt").is_file()
    assert "sitemap.xml" in (DOCS / "robots.txt").read_text()
    assert "spec-workbench/" in (DOCS / "sitemap.xml").read_text()
    assert (DOCS / ".nojekyll").is_file()
    for relative in sorted(local):
        assert (DOCS / relative).is_file(), relative
    preview = (DOCS / "social-preview.png").read_bytes()
    assert preview[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", preview[16:24]) == (1200, 630)


def test_pages_workflow_builds_static_docs_with_pages_actions():
    workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "branches: [main]" in workflow
    assert "workflow_dispatch:" in workflow
    assert "pages: write" in workflow and "id-token: write" in workflow
    assert "actions/configure-pages@" in workflow
    assert "path: ./docs" in workflow
    assert "actions/upload-pages-artifact@" in workflow
    assert "actions/deploy-pages@" in workflow
    assert "name: github-pages" in workflow
