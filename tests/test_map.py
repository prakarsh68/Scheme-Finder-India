"""The inline map: static/india_map.svg and how the page serves it."""

import base64
import hashlib
import re
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import MAP_SVG, create_app, render_page
from app.schemes import STATES

ROOT = Path(__file__).resolve().parent.parent
SVG = MAP_SVG.read_text(encoding="utf-8")
MAP_URL = "https://commons.wikimedia.org/wiki/File:India-map-en.svg"
LICENCE_URL = "https://creativecommons.org/licenses/by-sa/3.0/"


def tags_with(attr_pattern):
    return [a for a in re.findall(r"<\w+\b([^>]*)>", SVG) if re.search(attr_pattern, a)]


def code(attrs):
    return re.search(r'data-code="([^"]*)"', attrs).group(1)


def client():
    return TestClient(create_app(mode="sample", csv_path=ROOT / "tests" / "sample_schemes.csv",
                                 today=lambda: date(2026, 12, 17)))


def test_svg_has_36_controls_one_per_state():
    controls = tags_with(r'class="control\b')
    assert len(controls) == 36
    assert sorted(code(a) for a in controls) == sorted(STATES)


def test_controls_are_keyboard_buttons():
    for a in tags_with(r'class="control\b'):
        assert 'role="button"' in a and 'tabindex="0"' in a and 'aria-pressed="false"' in a


def test_map_codes_are_the_project_codes():
    codes = {code(a) for a in tags_with(r"data-code=")}
    assert codes == set(STATES)
    assert "DNHDD" in STATES and STATES["DNHDD"][0].startswith("Dadra")


def test_svg_has_no_scripts_or_handlers():
    assert "<script" not in SVG.lower()
    assert not re.search(r"\son\w+\s*=", SVG)


def test_page_has_svg_inline_unchanged():
    for path in ("/", "/index.html"):
        html = client().get(path).text
        assert SVG[SVG.index("<svg"):] in html
        assert "<!-- MAP -->" not in html


def test_csp_allows_only_the_svg_style_block():
    res = client().get("/")
    block = re.search(r"<style[^>]*>(.*?)</style>", SVG, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(block.encode()).digest()).decode()
    policy = res.headers["content-security-policy"]
    assert f"style-src 'self' 'sha256-{digest}';" in policy
    assert "unsafe-inline" not in policy


def test_api_responses_keep_strict_csp():
    policy = client().get("/api/states").headers["content-security-policy"]
    assert "style-src 'self';" in policy


def test_missing_svg_gives_page_without_map(tmp_path):
    html, policy = render_page(tmp_path / "none.svg")
    assert "<svg" not in html and "style-src 'self';" in policy


def test_credit_in_page_svg_and_readme():
    html = client().get("/").text
    credit = html[html.index('class="map-credit"'):]
    credit = credit[:credit.index("</p>")]
    assert "Rajeshodayanchal at Malayalam Wikipedia" in credit
    assert f'href="{MAP_URL}"' in credit and f'href="{LICENCE_URL}"' in credit
    assert "Jammu and Kashmir and Ladakh are shown as one shape" in credit
    assert re.search(r"<!--[^>]*Rajeshodayanchal[^>]*CC BY-SA 3\.0", SVG)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Rajeshodayanchal" in readme and MAP_URL in readme and LICENCE_URL in readme
