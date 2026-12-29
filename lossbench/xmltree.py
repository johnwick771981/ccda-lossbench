"""A small XML tree that remembers line numbers and ignores namespace prefixes.

C-CDA fragments often use prefixes that are declared elsewhere, so names are
compared without them ("xsi:type" becomes "type").
"""
from xml.parsers import expat


class XmlError(ValueError):
    pass


class Node:
    __slots__ = ("tag", "attrs", "children", "parent", "line", "end", "_text")

    def __init__(self, tag, attrs, parent, line):
        self.tag, self.attrs, self.parent, self.line = tag, attrs, parent, line
        self.end, self.children, self._text = line, [], []

    def get(self, name, default=None):
        return self.attrs.get(name, default)

    @property
    def text(self):
        """All text inside this node, with whitespace collapsed."""
        parts = []
        stack = [self]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            else:
                stack.extend(reversed(item._text))
        return " ".join("".join(parts).split())

    def all(self, *path):
        nodes = [self]
        for name in path:
            nodes = [c for n in nodes for c in n.children if c.tag == name]
        return nodes

    def first(self, *path):
        found = self.all(*path)
        return found[0] if found else None

    def walk(self):
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def ancestors(self):
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def has_template(self, root):
        return any(t.get("root") == root for t in self.all("templateId"))


def _local(name):
    return name.rsplit(":", 1)[-1]


def parse(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    parser = expat.ParserCreate()
    parser.buffer_text = True
    root, current = None, None

    def start(tag, attrs):
        nonlocal root, current
        node = Node(_local(tag), {_local(k): v for k, v in attrs.items()}, current, parser.CurrentLineNumber)
        if current is None:
            root = node
        else:
            current.children.append(node)
            current._text.append(node)
        current = node

    def end(_tag):
        nonlocal current
        current.end = parser.CurrentLineNumber
        current = current.parent

    def chars(text):
        if current is not None:
            current._text.append(text)

    def doctype(*_):
        raise XmlError("documents with a DOCTYPE are not accepted")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler, parser.StartDoctypeDeclHandler = chars, doctype
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise XmlError(f"not well-formed XML: {error}") from error
    return root
