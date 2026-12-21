"""Read the panel's rendered controls in integration and stand tests.

WHAT: Select elements in a page or an HTMX fragment by their actual attributes.
WHY: The shell has its own icons and repeated controls outside the region under test.
HOW: Feed HTML events into a standard-library tree, closing HTML void elements
     immediately. Keep markup and field values out of selection failures.
"""

from html.parser import HTMLParser
from xml.etree import ElementTree as ET

_VOID = set("area base br col embed hr img input link meta param source track wbr".split())


class _Panel(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tree = ET.TreeBuilder()
        self.tree.start("document", {})

    def handle_starttag(self, tag, attrs):
        self.tree.start(tag, {key: value or "" for key, value in attrs})
        if tag in _VOID:
            self.tree.end(tag)

    def handle_endtag(self, tag):
        if tag not in _VOID:
            self.tree.end(tag)

    def handle_data(self, data):
        self.tree.data(data)


def dom(markup: str) -> ET.Element:
    parser = _Panel()
    parser.feed(markup)
    parser.close()
    parser.tree.end("document")
    return parser.tree.close()


def text_of(element: ET.Element) -> str:
    return " ".join(" ".join(element.itertext()).split())


def one(root: ET.Element, path: str, *, label: str | None = None) -> ET.Element:
    matches = root.findall(path)
    if label is not None:
        matches = [item for item in matches if text_of(item) == label]
    assert len(matches) == 1, f"Expected one {path} ({label}), found {len(matches)}"
    return matches[0]
