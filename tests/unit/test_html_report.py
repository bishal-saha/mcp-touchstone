"""p6-s04: the HTML report never lets server text become markup."""

from html.parser import HTMLParser

from mcp_touchstone.report.html_report import CSP, esc, render_html
from tests.reports import sample_report


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attributes: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        self.attributes += attrs


def parsed() -> Tags:
    parser = Tags()
    parser.feed(render_html(sample_report()))
    return parser


def test_server_text_never_becomes_a_tag_or_handler() -> None:
    page = parsed()
    assert "script" not in page.tags
    assert not [name for name, _ in page.attributes if name.startswith("on")]
    assert "&lt;script&gt;" in render_html(sample_report())


def test_csp_forbids_everything_but_inline_style() -> None:
    assert "default-src 'none'" in CSP
    assert f'content="{CSP}"' in render_html(sample_report())


def test_escape_helper() -> None:
    assert esc('"><img src=x onerror=1>') == "&quot;&gt;&lt;img src=x onerror=1&gt;"
    assert "‮" not in esc("abc‮def") and "\x1b" not in esc("\x1b[31m")


def test_content() -> None:
    page = render_html(sample_report())
    assert "worst finding: critical" in page
    assert page.count("<details open>") == 2
    assert "needs sandbox" in page and "KeyError: x" in page
