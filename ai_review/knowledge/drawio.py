"""draw.io diagrams as text: the parts, what holds them, and what connects to what. No model is needed for this."""
from __future__ import annotations

import base64
import re
import struct
import zlib
from collections import Counter
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

LIMIT = 30 * 1024 * 1024  # unpacked size
SHAPES = {"rhombus": "decision", "cylinder": "database", "cylinder3": "database", "datastore": "database", "umlActor": "actor", "actor": "actor", "cloud": "cloud", "document": "document", "note": "note", "queue": "queue"}


def inflate(data: bytes, wbits: int) -> bytes:
    z = zlib.decompressobj(wbits)
    out = z.decompress(data, LIMIT)
    if z.unconsumed_tail:
        raise ValueError("the diagram is too large")
    return out


def from_png(data: bytes) -> str:
    """The diagram that draw.io keeps inside a PNG it exports."""
    at = 8
    while at + 12 <= len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        key, _, rest = body.partition(b"\0")
        if kind in (b"tEXt", b"zTXt", b"iTXt") and key in (b"mxfile", b"mxGraphModel"):
            if kind == b"zTXt":
                rest = inflate(rest[1:], zlib.MAX_WBITS)
            elif kind == b"iTXt":
                packed, text = rest[0], rest[2:].split(b"\0", 2)[2]
                rest = inflate(text, zlib.MAX_WBITS) if packed else text
            return unquote(rest.decode("utf-8", "replace"))
        at += 12 + size
    return ""


def parse(text: str | bytes) -> ET.Element:
    if (b"<!ENTITY" if isinstance(text, bytes) else "<!ENTITY") in text:
        raise ValueError("the file defines entities, which is not allowed")
    try:
        return ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(f"not a draw.io file: {e}") from None


def root_of(data: bytes) -> ET.Element | None:
    """The <mxfile> or <mxGraphModel> in a .drawio, .xml, .png or .svg file. None if the file holds no diagram."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        text = from_png(data)
        return parse(text) if text else None
    if data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] != b"<":
        return None
    root = parse(data)
    if root.tag.endswith("}svg") or root.tag == "svg":
        inside = root.get("content", "")
        return parse(inside) if inside.lstrip().startswith("<") else None
    return root if root.tag in ("mxfile", "mxGraphModel") else None


def plain(html: str) -> str:
    return " ".join(BeautifulSoup(re.sub(r"<(br|/div|/p|/li|/tr|/h\d|hr)\b[^>]*>", " ", html), "html.parser").get_text().split()) if html else ""


def style(cell: ET.Element) -> dict[str, str]:
    return {k: v for k, _, v in (x.partition("=") for x in cell.get("style", "").split(";") if x)}


class Sheet:
    """One page of a diagram."""

    def __init__(self, model: ET.Element):
        self.cells: dict[str, ET.Element] = {}
        self.label: dict[str, str] = {}
        self.extra: dict[str, str] = {}
        for el in model.iter():
            if el.tag in ("object", "UserObject"):  # a shape with data of its own
                cell = el.find("mxCell")
                if cell is None:
                    continue
                cid, label = el.get("id", ""), el.get("label", "")
                data = {k: v for k, v in el.attrib.items() if k not in ("id", "label", "placeholders", "link") and v}
                if el.get("placeholders") == "1":
                    label = re.sub(r"%([\w -]+)%", lambda m, d=data: d.get(m[1], m[0]), label)
                self.extra[cid] = ", ".join(f"{k}: {plain(v)}" for k, v in data.items() if plain(v))
            elif el.tag == "mxCell" and el.get("id") is not None:
                cell, cid, label = el, el.get("id", ""), el.get("value", "")
            else:
                continue
            self.cells[cid], self.label[cid] = cell, plain(label)
        self.kids: dict[str, list[str]] = {}
        for cid, c in self.cells.items():
            self.kids.setdefault(c.get("parent", ""), []).append(cid)
        self.count = Counter(self.label.values())

    def is_edge(self, cid: str) -> bool:
        return self.cells[cid].get("edge") == "1"

    def hidden(self, cid: str) -> bool:
        seen = set()
        while cid in self.cells and cid not in seen:
            if self.cells[cid].get("visible") == "0":
                return True
            seen.add(cid)
            cid = self.cells[cid].get("parent", "")
        return False

    def shape(self, cid: str) -> str:
        s = style(self.cells[cid])
        return next((SHAPES[x] for x in (s.get("shape", ""), *s) if x in SHAPES), "")

    def within(self, cid: str) -> str:
        seen, up = {cid}, self.cells[cid].get("parent", "")
        while up in self.cells and up not in seen:
            if self.label[up] and not self.is_edge(up):
                return self.label[up]
            seen.add(up)
            up = self.cells[up].get("parent", "")
        return ""

    def name(self, cid: str | None) -> str:
        if not cid or cid not in self.cells:
            return "(not attached)"
        if self.is_edge(cid):
            return f"the line {self.label[cid] or self.name_ends(cid)}"
        label = self.label[cid]
        if not label:  # often an icon with its text in a shape next to it or inside it
            inner = [self.label[k] for k in self.kids.get(cid, []) if self.label[k] and not self.is_edge(k)]
            label = inner[0] if len(inner) == 1 else f"(unnamed {self.shape(cid) or 'shape'}{' with ' + ', '.join(inner[:4]) if inner else ''})"
        around = self.within(cid) if self.count[self.label[cid]] > 1 or not self.label[cid] else ""
        return f"{label} (in {around})" if around else label

    def name_ends(self, cid: str) -> str:
        c = self.cells[cid]
        ends = [self.label.get(c.get(x, ""), "") or "?" for x in ("source", "target")]
        return f"between {ends[0]} and {ends[1]}"

    def parts(self, up: str, depth: int, seen: set[str]) -> list[str]:
        out = []
        for cid in self.kids.get(up, []):
            if cid in seen or self.is_edge(cid) or self.cells[cid].get("visible") == "0":
                continue
            seen.add(cid)
            text, extra, shape = self.label[cid], self.extra.get(cid, ""), self.shape(cid)
            if text or extra:
                out.append("  " * depth + f"- {text or '(unnamed)'}" + (f" [{shape}]" if shape else "") + (f" ({extra})" if extra else ""))
            out += self.parts(cid, depth + bool(text or extra), seen)
        return out

    def lines(self) -> list[str]:
        out = []
        for cid, c in self.cells.items():
            if not self.is_edge(cid) or self.hidden(cid):
                continue
            words = " / ".join(x for x in (self.label[cid], *(self.label[k] for k in self.kids.get(cid, []))) if x)
            a, b, s = c.get("source"), c.get("target"), style(c)
            if not a and not b and not words:
                continue  # a drawn line, not a connection
            start, end = s.get("startArrow", "none") not in ("none", ""), s.get("endArrow", "classic") not in ("none", "")
            if start and not end:
                a, b, start, end = b, a, False, True
            out.append(f"- {self.name(a)} {'<->' if start and end else '->' if end else '--'} {self.name(b)}" + (f": {words}" if words else ""))
        return out

    def text(self) -> str:
        parts, lines = self.parts("", 0, set()), self.lines()
        return "\n".join([*(["Parts:", *parts] if parts else []), *(["Connections:", *lines] if lines else [])])


def to_text(data: bytes, title: str) -> str | None:
    """The diagram in words. None if the file holds none. Raises ValueError if it is damaged."""
    root = root_of(data)
    if root is None:
        return None
    sheets = []
    for i, d in enumerate(root.findall("diagram") if root.tag == "mxfile" else [root], 1):
        model = d if d.tag == "mxGraphModel" else d.find("mxGraphModel")
        if model is None and (d.text or "").strip():
            packed = d.text.strip()
            try:
                model = parse(packed if packed.startswith("<") else unquote(inflate(base64.b64decode(packed), -15).decode("utf-8")))
            except (ValueError, zlib.error) as e:
                raise ValueError(f"page {i} of the diagram is damaged: {e}") from None
        body = Sheet(model).text() if model is not None else ""
        if body:
            sheets.append((d.get("name") or f"Page {i}", body))
    if not sheets:
        return f'Diagram "{title}" (draw.io) has no text or connections.'
    return f'Diagram "{title}" (draw.io)\n' + "\n\n".join((f"Page {name}\n" if len(sheets) > 1 else "") + body for name, body in sheets)
