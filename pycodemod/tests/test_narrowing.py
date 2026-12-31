# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A parameter is narrowed from what the body does with it, never past what it shows (W1515)."""

from mikemol.expect import That

from mikemol.pycodemod import narrowing

_SOURCE = """\
def keyed(cfg):
    return cfg["name"] + cfg["size"] + cfg.get("extra")


def arrays(arr):
    return arr.reshape(2).sum()


def stream(fh):
    fh.write("x")
    fh.flush()


def caller(fn):
    return fn(1)


def looped(xs):
    return [x for x in xs]


def indexed(seq):
    return seq[0]


def counted(box):
    return len(box)


def operand(n):
    return n + 1


def mapping_only(table):
    return table.items()


def _num(consts, name):
    return consts[name]


def reach(graph, node):
    return {n for n in graph[node]}


def by_position(items, i):
    return items[i] + items[-1] + items[len(items) - 1]


def by_position_name_alone(items, i):
    return items[i]


def sliced_and_keyed(rows, name):
    return rows[1:] + rows[name]


def attribute_keyed(table, entry):
    return table[entry.key]


def of_string(text):
    return text.strip().split(",") + [text.upper()]


def string_and_stream(box):
    return box.strip() + box.write("x")


def shared_method(items):
    return items.count("a")


def label(name):
    return name


def mixed(value):
    return value


def by_keyword(text, count):
    return text, count


def spread(item):
    return item


def keyed_text(cfg):
    return cfg["name"]


def unnamed(orphan):
    return orphan


def drive(args):
    label("a")
    label(f"{args}")
    mixed("a")
    mixed(3)
    by_keyword(text="x", count=1)
    spread(*args)
    keyed_text("x")


class Box:
    def put(self, item):
        return item.value

    def outer(self, a):
        def inner(a):
            return a["k"]

        return a.shape, inner


async def waiting(handle):
    return await handle.done()
"""


def _kind(qualname: str, param: str) -> narrowing.Narrowed:
    return narrowing.narrow(narrowing.uses_of(_SOURCE)[qualname][param])


def test_constant_string_keys_make_a_typeddict_of_those_keys() -> None:
    """Two subscripted keys and a dict method: the keys, sorted, and nothing about get."""
    That(_kind("keyed", "cfg")).equals(narrowing.Narrowed("typeddict", ("name", "size")))


def test_array_attributes_make_an_ndarray_and_other_attributes_a_protocol() -> None:
    """Reshape and sum are array methods; write and flush are a stream's, named in order."""
    That(_kind("arrays", "arr")).equals(narrowing.Narrowed("ndarray"))
    That(_kind("stream", "fh")).equals(narrowing.Narrowed("protocol", ("flush", "write")))


def test_a_call_an_index_a_loop_and_a_len_each_name_their_form() -> None:
    """Callable, Sequence, Iterable and Sized, in that order of preference."""
    That(_kind("caller", "fn").kind).equals("callable")
    That(_kind("indexed", "seq").kind).equals("sequence")
    That(_kind("looped", "xs").kind).equals("iterable")
    That(_kind("counted", "box").kind).equals("sized")


def test_dict_methods_alone_are_a_mapping_and_a_bare_operand_is_unconstrained() -> None:
    """An operand alone shows nothing, so the traced type is kept; items() shows a mapping."""
    That(_kind("mapping_only", "table").kind).equals("mapping")
    That(_kind("operand", "n")).equals(narrowing.Narrowed("unconstrained"))


def test_a_value_indexed_only_by_a_position_named_variable_is_a_sequence() -> None:
    """W2447: `items[i]` alone is a position, since no literal or len() index says so as well."""
    That(_kind("by_position_name_alone", "items").kind).equals("sequence")


def test_a_value_subscripted_by_a_variable_key_is_a_mapping_and_by_a_position_a_sequence() -> None:
    """W2111, el-openglo's misreads: consts[name] and graph[node] are mappings, items[i] is not."""
    That(_kind("_num", "consts").kind).equals("mapping")
    That(_kind("reach", "graph").kind).equals("mapping")
    That(_kind("attribute_keyed", "table").kind).equals("mapping")
    That(_kind("by_position", "items").kind).equals("sequence")
    That(_kind("sliced_and_keyed", "rows").kind).equals("sequence")


def test_a_parameter_read_only_through_string_only_methods_is_a_str() -> None:
    """W2112: strip, split and upper are str's; add write and it is a stream; count is shared."""
    That(_kind("of_string", "text")).equals(narrowing.Narrowed("str"))
    That(_kind("string_and_stream", "box").kind).equals("protocol")
    That(_kind("shared_method", "items").kind).equals("protocol")


def test_a_parameter_every_call_in_the_file_gives_a_str_is_a_str_and_no_other_is() -> None:
    """W2112: literals and f-strings in every call make a str; a 3, a `*args`, no call, do not."""
    That(_kind("label", "name")).equals(narrowing.Narrowed("str"))
    That(_kind("by_keyword", "text")).equals(narrowing.Narrowed("str"))
    That(_kind("by_keyword", "count").kind).equals("unconstrained")
    That(_kind("mixed", "value").kind).equals("unconstrained")
    That(_kind("spread", "item").kind).equals("unconstrained")
    That(_kind("unnamed", "orphan").kind).equals("unconstrained")
    That(_kind("keyed_text", "cfg").kind).equals("typeddict")


def test_self_is_skipped_methods_are_qualified_and_nested_parameters_are_their_own() -> None:
    """Box.put has `item` only; `a` in Box.outer is an array, `a` in inner is its own mapping."""
    uses = narrowing.uses_of(_SOURCE)
    That(set(uses["Box.put"])).equals({"item"})
    That(narrowing.narrow(uses["Box.put"]["item"])).equals(
        narrowing.Narrowed("protocol", ("value",))
    )
    That(narrowing.narrow(uses["Box.outer"]["a"]).kind).equals("ndarray")
    That(narrowing.narrow(uses["Box.outer.inner"]["a"])).equals(
        narrowing.Narrowed("typeddict", ("k",))
    )


def test_a_loop_body_is_read_for_the_uses_of_other_parameters() -> None:
    """A subscript of cfg inside `for x in xs` still makes cfg a typeddict of that key."""
    source = "def f(cfg, xs):\n    for x in xs:\n        cfg['name']\n"
    uses = narrowing.uses_of(source)["f"]
    That(narrowing.narrow(uses["cfg"])).equals(narrowing.Narrowed("typeddict", ("name",)))
    That(narrowing.narrow(uses["xs"]).kind).equals("iterable")


def test_an_async_function_is_read_like_any_other() -> None:
    """Awaiting a method of the handle reads that attribute, so the handle is a protocol."""
    That(_kind("waiting", "handle")).equals(narrowing.Narrowed("protocol", ("done",)))
