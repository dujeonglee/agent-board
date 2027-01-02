"""Wiki 화면의 점검과 그린 문서 (v1.87.0) — 실 브라우저."""

from __future__ import annotations

import pytest
from test_flow_draft import _wait
from test_wiki import _wiki_page

from agent_board import side_run

BAD = """# Bad
<script>document.title = 'bad'</script>
<img src=x onerror="document.title='bad'"> <button data-act="tidy">Tidy</button>
[run](javascript:document.title='bad') ![pic](http://127.0.0.1:9/x.png)
Put it in `a` or <name>.
"""
LINKS = """# Ports
See [the lock order](locks.md#first), [the scan](scan.md), [the site](https://example.com/a.md),
[a file](../src/a.py) and **this**.

| a | b |
|---|---|
| 1 | 2 |
"""
CHART = "```mermaid\ngraph TD\n  A[Start] --> B[End]\n```\n"
EVIL = (
    "```mermaid\n%%{init: {'securityLevel': 'loose'}}%%\ngraph TD\n"
    "  A[\"<img src=x onerror=document.title='bad'>\"] --> B\n"
    "  click B href \"javascript:document.title='bad'\"\n```\n"
)
BROKEN = "```mermaid\ngraph TD\n  A[[[ --> \n```\n"
SAID = "This diagram could not be drawn."


@pytest.fixture
def shop(wiki_root):
    folder = wiki_root / "shop"
    folder.mkdir(parents=True)
    return folder


def _open(page, file: str):
    page.click(f"[data-page='{file}'] > summary")
    body = page.locator(f"[data-page='{file}'] .md")
    assert _wait(lambda: body.count() and body.inner_html())
    return body


def _loads(page) -> list[str]:
    """이 화면이 부르는 mermaid."""
    asked = []
    page.on("request", lambda r: "mermaid" in r.url and asked.append(r.url))
    return asked


def test_the_check_is_shown_as_it_is_said(board, browser, shop, monkeypatch):
    found = {"problems": ["<a>.md is empty."], "notes": ["No other page links to b."]}
    monkeypatch.setattr(side_run, "check", lambda *_: found)
    page = _wiki_page(board, browser)
    titles = page.locator("#wiki h2").all_inner_texts()
    assert titles == ["Check", "Tidy log", "Pages"]
    assert page.locator(".check .fix").all_inner_texts() == found["problems"]
    assert page.locator(".check .mute").all_inner_texts() == found["notes"]
    monkeypatch.setattr(side_run, "check", lambda *_: {"problems": [], "notes": []})
    page.reload()
    page.wait_for_selector("#wiki h2", timeout=8000)
    assert "Nothing to fix." in page.inner_text("#wiki")


def test_links_of_a_page(board, browser, shop):
    (shop / "ports.md").write_text(LINKS)
    (shop / "locks.md").write_text("# Locks\n" + "line\n\n" * 200)
    (shop / "zoo.md").write_text("# Zoo\n" + "line\n\n" * 200)
    page = _wiki_page(board, browser, "#shop")
    asked = _loads(page)
    body = _open(page, "ports.md")
    assert body.locator("h1").inner_text() == "Ports"
    assert body.locator("strong").inner_text() == "this"
    assert body.locator("td").all_inner_texts() == ["1", "2"]
    assert body.locator("a").all_inner_texts() == ["the lock order", "the site"]
    assert body.locator(".dead").all_inner_texts() == ["the scan"]
    site = body.locator("a", has_text="the site")
    assert site.get_attribute("target") == "_blank"
    assert site.get_attribute("rel") == "noopener"
    for _ in range(2):  # 접힌 문서도, 이미 펼친 문서도
        page.evaluate("scrollTo(0, 0)")
        body.locator("a", has_text="the lock order").click()
        assert _wait(lambda: page.evaluate("scrollY") > 50)
        assert page.locator("[data-page='locks.md'][open] .md h1").count() == 1
    assert page.url.endswith("/wiki#shop") and asked == []


def test_what_a_page_says_does_not_run(board, browser, shop):
    (shop / "bad.md").write_text(BAD + EVIL)
    page = _wiki_page(board, browser)
    asked = []
    page.on("request", lambda r: asked.append(r.url))
    body = _open(page, "bad.md")
    page.wait_for_selector(".diagram svg, .md div.mute", timeout=15000)
    said = body.inner_text()
    assert "<script>document.title" in said and "<name>" in said  # 글자로 보인다
    assert (
        body.locator("script, button, img[onerror], a[href^='javascript']").count() == 0
    )
    links = page.evaluate(
        "[...document.querySelectorAll('.md a')].map((a) => a.getAttribute('href')"
        " || a.getAttributeNS('http://www.w3.org/1999/xlink', 'href'))"
    )
    assert not [x for x in links if x and "javascript" in x]
    page.wait_for_timeout(300)
    assert page.title() == "Wiki"
    assert not [u for u in asked if "x.png" in u]


def test_a_diagram_is_drawn_once(board, browser, shop):
    (shop / "a.md").write_text("# A\n" + CHART)
    (shop / "b.md").write_text("# B\n" + CHART + BROKEN)
    page = _wiki_page(board, browser)
    asked = _loads(page)
    a = _open(page, "a.md")
    page.wait_for_selector("[data-page='a.md'] .diagram svg", timeout=15000)
    assert "Start" in a.inner_text() and a.locator("pre").count() == 0
    first = a.locator("svg").get_attribute("id")
    page.evaluate(
        "() => { window.DREW = 0; const r = mermaid.render;"
        " mermaid.render = (...a) => (DREW++, r(...a)); }"
    )
    b = _open(page, "b.md")
    assert b.locator("svg").get_attribute("id") == first  # 같은 글은 그린 것을 쓴다
    assert _wait(lambda: SAID in b.inner_text())
    assert "A[[[" in b.locator("pre").inner_text()
    page.click("[data-page='b.md'] > summary")  # 다시 그려도 계산하지 않는다
    assert a.locator("svg").get_attribute("id") == first
    assert page.evaluate("DREW") == 1 and len(asked) == 1
    assert page.locator("body > div").count() == 0  # 그리다 만 조각이 남지 않는다
    page.emulate_media(color_scheme="dark")  # 새 색으로 다시 그린다
    assert _wait(
        lambda: (
            a.locator("svg").count() and a.locator("svg").get_attribute("id") != first
        )
    )
