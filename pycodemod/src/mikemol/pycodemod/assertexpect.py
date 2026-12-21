# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
r"""`assert` statements rewritten to `mikemol.expect` calls (W4075, W4106).

⚑⚑ A COMPARISON IS A METHOD ON A RECEIVER THAT FIXES `T` ON THE ACTUAL VALUE. `assert x == "a"`
with `x: int` is a mypy `comparison-overlap` error under `strict_equality`; `That(x).equals("a")` is
an `arg-type` error, and a two-argument function would have solved `T` as `object` and passed it.
So the mapping keeps the operand order and the receiver on the left:

    a == b   ->  That(a).equals(b)          x in c      ->  Having(c).contains(x)
    a != b   ->  That(a).not_equals(b)      x not in c  ->  Having(c).lacks(x)
    a is b   ->  That(a).is_same(b)         not x       ->  holds(not x)
    a is not b -> That(a).not_same(b)       x is not None -> present(x)
    isinstance(x, T) -> instance(x, T)      x           ->  needed(x)

A message (`assert c, why`) becomes the check's last argument. Any other shape (an ordering, a
chain, a call) is `holds(...)` or, for a bare value, `needed(...)`; nothing is skipped silently.

⚑⚑ A NARROWING SHAPE REBINDS WHEN THE NARROWED NAME IS READ AGAIN. `assert x is not None` narrows
`x` for every later line under mypy, and a check called as a statement does not, so on a plain name
read after the statement the call is rebound: `x = present(x)`. The rule is syntactic and needs no
types: `x = needed(x)` on a name that was never Optional is still type-correct. A MEMBER expression
(`a.b`) is not rebound, since `a.b = ...` is an assignment a frozen dataclass or a property refuses:
it becomes `holds(...)` and is LISTED for the caller to settle by hand, as is `isinstance` with a
tuple of types. With no later read, the call stands alone and keeps no rebind.

⚑⚑ A REBIND IS ONLY FOR A NAME THE FUNCTION BINDS ITSELF. `x = present(x)` makes `x` local for the
whole function, so on a module constant, an import or a closure variable it would raise
UnboundLocalError where the `assert` ran (mypy does not flag it). libcst's scope analysis says
whether the statement's own scope holds an assignment of the name (a parameter, an assignment, a
for, with or except target); any other name read again becomes `holds(...)` and is LISTED.

⚑ THE IMPORT IS ADDED, NOT PLACED: the new `from mikemol.expect import ...` goes after the module's
last top-level import and the shared judge's isort pass puts it where the project's config says.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import override

import libcst as cst
import libcst.matchers as m
from libcst.metadata import MetadataWrapper, PositionProvider, ScopeProvider

MODULE = "mikemol.expect"

_COMPARES: dict[type[cst.BaseCompOp], tuple[str, str]] = {
    cst.Equal: ("That", "equals"),
    cst.NotEqual: ("That", "not_equals"),
    cst.Is: ("That", "is_same"),
    cst.IsNot: ("That", "not_same"),
    cst.In: ("Having", "contains"),
    cst.NotIn: ("Having", "lacks"),
}
_MEMBERSHIP = (cst.In, cst.NotIn)
_ISINSTANCE_ARGS = 2
_TUPLED = "isinstance with a tuple of types has no value-returning form"
_MEMBER_READ = "a member expression read again is narrowed by the statement; alias it by hand"
_UNBOUND = "a name this function does not bind is read again and rebinding makes it local; alias it"


@dataclass(frozen=True, slots=True)
class _Where:
    # The assert being rewritten, the message arguments it carried and where its statement ended.
    anchor: cst.Assert
    why: list[cst.BaseExpression]
    ended: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Planned:
    """The rewritten text, how many statements became calls, and those listed for a hand."""

    text: str
    converted: int
    listed: tuple[tuple[int, str, str], ...]


def _bare(node: cst.BaseExpression) -> cst.BaseExpression:
    # The expression without the parentheses its old position gave it.
    return node.with_changes(lpar=(), rpar=())


def _call(func: cst.BaseExpression, *args: cst.BaseExpression) -> cst.Call:
    return cst.Call(func=func, args=[cst.Arg(value=a) for a in args])


def _uncommaed[E: cst.CSTNode](elements: Sequence[E]) -> list[E]:
    # The elements with the last one's trailing comma dropped.
    return [*elements[:-1], elements[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)]


def _loosened(node: cst.BaseExpression) -> cst.BaseExpression:
    # An operand whose last element carries a comma has it dropped, so the formatter lays the
    # statement out afresh instead of keeping the old shape: a list, set or dict loses it whatever
    # its length, a tuple only when it has two elements or more, since `(x,)` is not `(x)`.
    # Each list is bound first: passed inline to `with_changes(**changes: Any)` it is list[Any].
    if isinstance(node, (cst.List, cst.Set)) and node.elements:
        items = _uncommaed(node.elements)
        return node.with_changes(elements=items)
    if isinstance(node, cst.Dict) and node.elements:
        pairs = _uncommaed(node.elements)
        return node.with_changes(elements=pairs)
    if isinstance(node, cst.Tuple) and len(node.elements) > 1:
        members = _uncommaed(node.elements)
        return node.with_changes(elements=members)
    return node


def _method(receiver: str, operand: cst.BaseExpression, name: str) -> cst.Attribute:
    return cst.Attribute(value=_call(cst.Name(receiver), _loosened(operand)), attr=cst.Name(name))


def _is_none(node: cst.BaseExpression) -> bool:
    return isinstance(node, cst.Name) and node.value == "None"


def _isinstance_args(test: cst.BaseExpression) -> list[cst.BaseExpression]:
    # [value, kind] of a plain two-argument `isinstance(value, kind)` call, else an empty list.
    if not (isinstance(test, cst.Call) and isinstance(test.func, cst.Name)):
        return []
    if test.func.value != "isinstance" or len(test.args) != _ISINSTANCE_ARGS:
        return []
    if any(a.star or a.keyword is not None for a in test.args):
        return []
    return [a.value for a in test.args]


def _plain(
    test: cst.BaseExpression, tupled: bool, where: _Where
) -> tuple[cst.BaseSmallStatement, str, str]:
    # A test no helper maps: `holds` for a negation, a comparison or a tuple isinstance (listed),
    # `needed` for any other value, such as a call.
    negated = isinstance(test, cst.UnaryOperation) and isinstance(test.operator, cst.Not)
    helper = "holds" if tupled or negated or isinstance(test, cst.Comparison) else "needed"
    call = _call(cst.Name(helper), _bare(test), *where.why)
    return cst.Expr(value=call), helper, _TUPLED if tupled else ""


class _Converter(cst.CSTTransformer):
    METADATA_DEPENDENCIES = (PositionProvider, ScopeProvider)

    def __init__(self) -> None:
        super().__init__()
        self.scopes: list[cst.CSTNode] = []
        self.names: list[str] = ["<module>"]
        self.used: set[str] = set()
        self.converted = 0
        self.listed: list[tuple[int, str, str]] = []

    @override
    def visit_Module(self, node: cst.Module) -> None:
        """Take the whole module as the scope of a module-level statement."""
        self.scopes.append(node)

    @override
    def visit_FunctionDef(self, node: cst.FunctionDef) -> None:
        """Enter a function: a name is read again only inside it."""
        self.scopes.append(node)
        self.names.append(node.name.value)

    @override
    def leave_FunctionDef(
        self, original_node: cst.FunctionDef, updated_node: cst.FunctionDef
    ) -> cst.FunctionDef:
        """Leave a function.

        Returns:
            the function as rewritten.

        """
        self.scopes.pop()
        self.names.pop()
        return updated_node

    def _read_after(self, target: cst.BaseExpression, after: tuple[int, int]) -> bool:
        # Whether the target's text is read again in the scope after the statement ended.
        scope = self.scopes[-1]
        if isinstance(target, cst.Name):
            attrs = {
                id(a.attr) for a in m.findall(scope, m.Attribute()) if isinstance(a, cst.Attribute)
            }
            keys = {
                id(a.keyword)
                for a in m.findall(scope, m.Arg())
                if isinstance(a, cst.Arg) and a.keyword
            }
            found: Sequence[cst.CSTNode] = [
                n
                for n in m.findall(scope, m.Name(value=target.value))
                if id(n) not in attrs and id(n) not in keys
            ]
        else:
            code = cst.Module(body=[]).code_for_node(target)
            found = [
                n
                for n in m.findall(scope, m.Attribute())
                if isinstance(n, cst.Attribute) and cst.Module(body=[]).code_for_node(n) == code
            ]
        for node in found:
            start = self.get_metadata(PositionProvider, node).start
            if (start.line, start.column) > after:
                return True
        return False

    def _cannot_rebind(self, target: cst.BaseExpression, anchor: cst.Assert) -> str:
        # Why the rewritten statement may not assign to the target, or "" when it may: a member
        # expression is never assigned, and a name must be one the statement's own scope binds.
        if not isinstance(target, cst.Name):
            return _MEMBER_READ
        scope = self.get_metadata(ScopeProvider, anchor)
        bound = scope is not None and any(a.scope is scope for a in scope[target.value])
        return "" if bound else _UNBOUND

    @override
    def leave_Assert(
        self, original_node: cst.Assert, updated_node: cst.Assert
    ) -> cst.BaseSmallStatement:
        """Rewrite one `assert` to its `mikemol.expect` call.

        Returns:
            the call as a statement, or an assignment when it rebinds a narrowed name.

        """
        end = self.get_metadata(PositionProvider, original_node).end
        line = self.get_metadata(PositionProvider, original_node).start.line
        why = [] if updated_node.msg is None else [updated_node.msg]
        where = _Where(original_node, why, (end.line, end.column))
        stmt, helper, hand = self._shape(updated_node.test, where)
        self.converted += 1
        self.used.add(helper)
        if hand:
            self.listed.append((line, self.names[-1], hand))
        return stmt.with_changes(semicolon=original_node.semicolon)

    def _compare(
        self, test: cst.Comparison, where: _Where
    ) -> tuple[cst.BaseSmallStatement, str, str]:
        # The shape of a one-operator comparison: a mapped receiver call, `present`, or `holds`.
        op = test.comparisons[0].operator
        right = test.comparisons[0].comparator
        if isinstance(op, cst.IsNot) and _is_none(right):
            return self._narrow("present", test.left, [], where, test)
        kind = type(op)
        if kind not in _COMPARES:
            return _plain(test, tupled=False, where=where)
        receiver, name = _COMPARES[kind]
        whole, part = (right, test.left) if kind in _MEMBERSHIP else (test.left, right)
        call = _call(_method(receiver, whole, name), _loosened(part), *where.why)
        return cst.Expr(value=call), receiver, ""

    def _shape(
        self, test: cst.BaseExpression, where: _Where
    ) -> tuple[cst.BaseSmallStatement, str, str]:
        # (statement, the expect name it uses, a hand note or "") for one asserted expression.
        if isinstance(test, cst.Comparison) and len(test.comparisons) == 1:
            return self._compare(test, where)
        pair = _isinstance_args(test)
        if pair and not isinstance(pair[1], cst.Tuple):
            return self._narrow("instance", pair[0], [pair[1]], where, test)
        if isinstance(test, (cst.Name, cst.Attribute)):
            return self._narrow("needed", test, [], where, test)
        return _plain(test, tupled=bool(pair), where=where)

    def _narrow(
        self,
        helper: str,
        target: cst.BaseExpression,
        extra: list[cst.BaseExpression],
        where: _Where,
        test: cst.BaseExpression,
    ) -> tuple[cst.BaseSmallStatement, str, str]:
        # The call that narrows `target`: alone when nothing reads it again, rebound when this
        # scope binds the name, and otherwise a `holds` with the reason it is left for a hand.
        call = _call(cst.Name(helper), target, *extra, *where.why)
        if not isinstance(target, (cst.Name, cst.Attribute)) or not self._read_after(
            target, where.ended
        ):
            return cst.Expr(value=call), helper, ""
        hand = self._cannot_rebind(target, where.anchor)
        if isinstance(target, cst.Name) and not hand:
            bound = cst.AssignTarget(target=cst.Name(target.value))
            return cst.Assign(targets=[bound], value=call), helper, ""
        fallback = test if helper != "needed" else _call(cst.Name("bool"), _bare(test))
        return cst.Expr(value=_call(cst.Name("holds"), _bare(fallback), *where.why)), "holds", hand


def _expect_imports(stmt: cst.BaseStatement) -> list[cst.ImportFrom]:
    # The `from mikemol.expect import ...` clauses a module-level simple statement holds.
    if not isinstance(stmt, cst.SimpleStatementLine):
        return []
    return [
        item
        for item in stmt.body
        if isinstance(item, cst.ImportFrom)
        and item.relative == ()
        and item.module is not None
        and cst.Module(body=[]).code_for_node(item.module) == MODULE
    ]


def _import_line(names: Sequence[str]) -> cst.SimpleStatementLine:
    aliases = [cst.ImportAlias(name=cst.Name(n)) for n in sorted(names)]
    module = cst.Attribute(value=cst.Name("mikemol"), attr=cst.Name("expect"))
    return cst.SimpleStatementLine(body=[cst.ImportFrom(module=module, names=aliases)])


def _with_import(module: cst.Module, names: set[str]) -> cst.Module:
    # The module with the names imported: merged into an existing import, else a new line placed
    # after the last top-level import (the project's isort pass settles the block).
    body = list(module.body)
    held = [i for i, stmt in enumerate(body) if _expect_imports(stmt)]
    have: set[str] = set()
    for index in held:
        for found in _expect_imports(body[index]):
            if not isinstance(found.names, cst.ImportStar):
                have.update(a.name.value for a in found.names if isinstance(a.name, cst.Name))
    if not names - have:
        return module
    line = _import_line(sorted(have | names))
    if held:
        body[held[0]] = line
        kept = [s for i, s in enumerate(body) if i not in held[1:]]
        return module.with_changes(body=kept)
    last = -1
    for index, stmt in enumerate(body):
        if isinstance(stmt, (cst.ClassDef, cst.FunctionDef)):
            break
        if isinstance(stmt, cst.SimpleStatementLine) and any(
            isinstance(item, (cst.Import, cst.ImportFrom)) for item in stmt.body
        ):
            last = index
    body.insert(last + 1, line)
    return module.with_changes(body=body)


def plan(text: str) -> Planned:
    """Rewrite every `assert` statement in a module to a `mikemol.expect` call.

    Returns:
        the Planned text; unchanged with 0 converted when the module has no `assert`.

    """
    module = cst.parse_module(text)
    converter = _Converter()
    changed = MetadataWrapper(module).visit(converter)
    if not converter.converted:
        return Planned(text, 0, ())
    imported = _with_import(changed, converter.used)
    return Planned(imported.code, converter.converted, tuple(sorted(converter.listed)))
