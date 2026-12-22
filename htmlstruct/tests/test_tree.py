# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the tolerant tree: well-formed input, then each thing a real page gets wrong.

W949. ⚑ THE WELL-FORMED DOCUMENT IS THE POSITIVE CONTROL: without it, "a stray end tag is ignored"
cannot be told from a parser that ignores every end tag.
"""

from __future__ import annotations

from mikemol.expect import Having, That, instance

from mikemol.htmlstruct import tree


def _doc(source: bytes | str) -> tree.Node:
    parsed = tree.parse(source)
    return instance(parsed, tree.Node)


def _tags(node: tree.Node) -> list[str]:
    return [e.tag for e in tree.elements(node)]


def _first(node: tree.Node) -> tree.Node:
    child = node.children[0]
    return instance(child, tree.Node)


def test_a_well_formed_document_nests_as_written() -> None:
    """The control: tags, attributes in order, and text land where the source put them."""
    doc = _doc('<div id="a" class="b"><p>hi <b>there</b></p></div>')
    That(_tags(doc)).equals([tree.ROOT, "div", "p", "b"])
    div = _first(doc)
    That(div.attrs).equals((("id", "a"), ("class", "b")))
    That(div.attr("id")).equals("a")
    That(div.attr("nope")).is_same(None)


def test_a_void_element_has_no_children_whether_or_not_it_is_closed() -> None:
    """`<br>` then text is a sibling of the br, not its child."""
    para = _first(_doc("<p>a<br>b<img src=x></p>"))
    kinds = [c.tag if isinstance(c, tree.Node) else c for c in para.children]
    That(kinds).equals(["a", "br", "b", "img"])


def test_an_attribute_without_a_value_is_the_empty_string() -> None:
    """`<input disabled>` has disabled="" rather than None."""
    That(_first(_doc("<input disabled>")).attrs).equals((("disabled", ""),))


def test_a_self_closed_element_has_no_children_even_when_it_is_not_void() -> None:
    """`<span/>` is complete at once: the text after it is a sibling, not inside it."""
    para = _first(_doc('<p><span id="s"/>x</p>'))
    span, text = para.children
    span = instance(span, tree.Node)
    That((span.tag, span.children, span.attr("id"))).equals(("span", (), "s"))
    That(text).equals("x")


def test_a_stray_end_tag_is_ignored() -> None:
    """`</span>` with no open span changes nothing."""
    doc = _doc("<p>x</span>y</p>")
    That(_tags(doc)).equals([tree.ROOT, "p"])
    That(_first(doc).children).equals(("x", "y"))


def test_an_end_tag_closes_what_was_opened_inside_it() -> None:
    """`<div><p><b>x</div>y` closes b and p with the div; y is outside."""
    doc = _doc("<div><p><b>x</div>y")
    That(_tags(doc)).equals([tree.ROOT, "div", "p", "b"])
    That(doc.children[-1]).equals("y")


def test_what_is_still_open_at_the_end_is_closed() -> None:
    """An unterminated document still yields every element."""
    That(_tags(_doc("<ul><li>a<li>b"))).equals([tree.ROOT, "ul", "li", "li"])


def test_character_references_are_decoded() -> None:
    """`&amp;` reads as an ampersand."""
    para = _first(_doc("<p>a &amp; b</p>"))
    Having("".join(c for c in para.children if isinstance(c, str))).contains("a & b")


def test_bytes_that_are_not_text_are_a_skip_with_a_reason() -> None:
    """A value, not an exception, and not a tree of replacement characters."""
    parsed = tree.parse(b"<p>\xff\xfe</p>")
    parsed = instance(parsed, tree.Skip)
    Having(parsed.reason).contains("not UTF-8")


def test_a_byte_order_mark_is_not_content() -> None:
    """UTF-8 with a BOM parses the same as without."""
    That(_doc(b"\xef\xbb\xbf<p>x</p>")).equals(_doc("<p>x</p>"))


def test_an_empty_document_is_an_empty_root() -> None:
    """Nothing in, a root with no children out; not a Skip."""
    That(_doc("")).equals(tree.Node(tree.ROOT, (), ()))
