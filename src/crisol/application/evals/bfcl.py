"""BFCL tool-call items: the loader and the answer check.

The items come from the Berkeley Function Calling Leaderboard (Apache 2.0,
see `config/bench/bfcl/ATTRIBUTION.md`). The check ports the rules of
BFCL's `simple_function_checker` (`ast_checker.py`, read at the commit
pinned in the attribution file) for the single-call categories
`simple_python` and `multiple`:

- exactly one call, whose name matches after unescaping;
- every required parameter is present;
- a parameter the function does not have is an error;
- a value of the wrong type is an error, except that an int is accepted
  where a number is expected;
- strings are compared after `standardize_string`;
- other values must be among the accepted values;
- an omitted parameter is fine only when `""` is accepted for it.

Not ported, and UNVERIFIED against real use: the "variable" rule (a value
of the accepted answers' type is allowed in place of the declared type),
the type check of an object's inner values (an object is compared whole
against the accepted `AnswerObject` values), and the one-level limit on
nested type checks (this module recurses). Quirks kept from the original:
`True == 1` in the accepted-value test, and array order matters.

The file is ordered constants, classes, then functions.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from crisol.domain.evals import (
    AnswerObject,
    AnswerValue,
    EvalItem,
    EvalSuite,
    ExpectedCall,
    one_line,
)

SUITE = EvalSuite.BFCL
ESCAPED_DOT = "__dot__"
OPTIONAL_MARK = ""
IGNORED_CHARS = re.compile(r"[ ,./\-_*^]")
# Tags a standardized object; a private instance, so no JSON value equals it.
OBJECT_MARKER = object()

type Verdict = tuple[bool, str]


@dataclass(frozen=True, slots=True)
class ReturnedCall:
    """
    One tool call the model returned.

    :ivar str name: The function name as sent to the API (escaped).
    :ivar tuple[tuple[str, object], ...] arguments: The arguments as
        (name, value) pairs. Values come from JSON: str, int, float, bool,
        None, or a list or tuple of those.
    """

    name: str
    arguments: tuple[tuple[str, object], ...] = ()


def escape_name(name: str) -> str:
    """
    Make a function name safe for the API by replacing dots.

    :param str name: The BFCL function name, such as `math.factorial`.
    :returns: The name with each `.` replaced by `__dot__`.
    :rtype: str
    """
    return name.replace(".", ESCAPED_DOT)


def unescape_name(name: str) -> str:
    """
    Undo `escape_name`.

    :param str name: A name that may hold `__dot__`.
    :returns: The name with each `__dot__` replaced by `.`.
    :rtype: str
    """
    return name.replace(ESCAPED_DOT, ".")


def load_bfcl_items(path: Path) -> tuple[EvalItem, ...]:
    """
    Read the stored BFCL items.

    Tool names in the returned items are escaped, ready to send to the
    model. Expected call names keep the dots of the source.

    :param Path path: The JSON lines file.
    :returns: The items in file order.
    :rtype: tuple[EvalItem, ...]
    :raises OSError: If the file cannot be read.
    :raises ValueError: If a line is not valid JSON or an item is invalid.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    return tuple(_item_from_line(line) for line in lines if line.strip())


def _item_from_line(line: str) -> EvalItem:
    """
    Build one item from one stored line.

    :param str line: A JSON object with id, prompt, tools and expected.
    :returns: The item.
    :rtype: EvalItem
    """
    data = json.loads(line)
    return EvalItem(
        item_id=data["id"],
        suite=SUITE,
        prompt=data["prompt"],
        calls=tuple(_expected_call(e) for e in data["expected"]),
        tools=tuple(_escaped_tool_text(t) for t in data["tools"]),
    )


def _expected_call(data: dict[str, object]) -> ExpectedCall:
    """
    Build an expected call from its stored form.

    :param dict[str, object] data: `{"name", "arguments": {p: [values]}}`.
    :returns: The call, with lists turned into tuples.
    :rtype: ExpectedCall
    """
    arguments = data["arguments"]
    assert isinstance(arguments, dict)
    pairs = tuple(
        (name, tuple(_freeze(v) for v in values))
        for name, values in arguments.items()
    )
    return ExpectedCall(str(data["name"]), pairs)


def _escaped_tool_text(tool: dict[str, dict[str, object]]) -> str:
    """
    Dump a tool schema as JSON text with its name escaped.

    :param dict tool: An OpenAI-format tool.
    :returns: The JSON text.
    :rtype: str
    """
    function = tool["function"]
    escaped = {**function, "name": escape_name(str(function["name"]))}
    return json.dumps({**tool, "function": escaped})


def _freeze(value: object) -> AnswerValue:
    """
    Turn lists into tuples and objects into `AnswerObject`, recursively.

    :param object value: A JSON value.
    :returns: The same value with tuples for lists and `AnswerObject`
        for objects.
    :rtype: AnswerValue
    """
    if isinstance(value, list | tuple):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, dict):
        return AnswerObject(tuple((k, _freeze(v)) for k, v in value.items()))
    return value  # type: ignore[return-value]


def check_bfcl(item: EvalItem, calls: tuple[ReturnedCall, ...]) -> Verdict:
    """
    Check the model's tool calls against an item.

    :param EvalItem item: A `bfcl` item.
    :param tuple[ReturnedCall, ...] calls: What the model returned.
    :returns: Whether it passed and a one-line reason, at most 200
        characters.
    :rtype: tuple[bool, str]
    """
    if len(calls) != 1:
        return False, f"expected exactly 1 call, got {len(calls)}"
    returned = calls[0]
    name = unescape_name(returned.name)
    matching = [c for c in item.calls if c.name == name]
    if not matching:
        return False, one_line(f"wrong function name {name!r}")
    schema = _function_schema(item, name)
    errors = [_call_error(c, returned, schema) for c in matching]
    if "" in errors:
        return True, "ok"
    return False, one_line(errors[0])


def _function_schema(item: EvalItem, name: str) -> dict[str, object]:
    """
    Find the parameter schema of a function among the item's tools.

    :param EvalItem item: The item.
    :param str name: The unescaped function name.
    :returns: The `parameters` object, or an empty dict if the function is
        not found or declares no `parameters`.
    :rtype: dict[str, object]
    """
    for text in item.tools:
        function = json.loads(text)["function"]
        if unescape_name(function["name"]) == name:
            return dict(function.get("parameters", {}))
    return {}


def _call_error(
    expected: ExpectedCall,
    returned: ReturnedCall,
    schema: dict[str, object],
) -> str:
    """
    Compare one returned call with one accepted call.

    :param ExpectedCall expected: The accepted call.
    :param ReturnedCall returned: The model's call.
    :param dict[str, object] schema: The function's parameters schema.
    :returns: An empty string when it matches, else the first problem.
    :rtype: str
    """
    given = dict(returned.arguments)
    accepted = dict(expected.arguments)
    properties = schema.get("properties", {})
    assert isinstance(properties, dict)
    required = schema.get("required", [])
    assert isinstance(required, list)
    for param in required:
        if param not in given:
            return f"missing required parameter {param!r}"
    for param, value in given.items():
        if param not in properties or param not in accepted:
            return f"unexpected parameter {param!r}"
        error = _value_error(param, value, properties[param], accepted[param])
        if error:
            return error
    return _missing_optional(accepted, given)


def _missing_optional(
    accepted: dict[str, tuple[AnswerValue, ...]], given: dict[str, object]
) -> str:
    """
    Find an omitted parameter that the item does not mark optional.

    :param dict accepted: The accepted values per parameter.
    :param dict[str, object] given: The parameters the model gave.
    :returns: An empty string when all omissions are allowed, else the
        problem.
    :rtype: str
    """
    for param, values in accepted.items():
        optional = OPTIONAL_MARK in values
        if param not in given and not optional:
            return f"parameter {param!r} omitted but not optional"
    return ""


def _value_error(
    param: str,
    value: object,
    prop: dict[str, object],
    accepted: tuple[AnswerValue, ...],
) -> str:
    """
    Check one value's type and then whether it is accepted.

    :param str param: The parameter name.
    :param object value: The value the model gave.
    :param dict[str, object] prop: The parameter's schema.
    :param tuple accepted: The accepted values.
    :returns: An empty string when fine, else the problem.
    :rtype: str
    """
    if not _has_type(value, prop):
        return f"wrong type for {param!r}: {value!r}"
    if _is_accepted(value, accepted):
        return ""
    return f"value not accepted for {param!r}: {value!r}"


def _has_type(value: object, prop: dict[str, object]) -> bool:
    """
    Check a value against a JSON Schema type, recursing into arrays.

    A missing type accepts anything. An int is accepted for `number`. A
    bool is never an int or a number.

    :param object value: The value.
    :param dict[str, object] prop: The schema with an optional `type`.
    :returns: True when the value fits.
    :rtype: bool
    """
    kind = prop.get("type")
    if kind == "array":
        return _array_fits(value, prop)
    if kind == "number":
        return type(value) in (int, float)
    scalar_types: dict[object, type] = {
        "string": str,
        "integer": int,
        "boolean": bool,
    }
    return kind not in scalar_types or type(value) is scalar_types[kind]


def _array_fits(value: object, prop: dict[str, object]) -> bool:
    """
    Check an array and, when the schema gives `items`, each element.

    :param object value: The value.
    :param dict[str, object] prop: The array schema.
    :returns: True when it is a list or tuple with fitting elements.
    :rtype: bool
    """
    if not isinstance(value, list | tuple):
        return False
    items = prop.get("items")
    if not isinstance(items, dict):
        return True
    return all(_has_type(v, items) for v in value)


def _is_accepted(value: object, accepted: tuple[AnswerValue, ...]) -> bool:
    """
    Check a value against the accepted values.

    Strings, also inside arrays, are standardized first.

    :param object value: The value.
    :param tuple accepted: The accepted values.
    :returns: True when the value is among them.
    :rtype: bool
    """
    return _standard(value) in [_standard(a) for a in accepted]


def _standard(value: object) -> object:
    """
    Standardize strings, turn lists into tuples and objects into sorted
    key-value tuples, recursively.

    :param object value: A value.
    :returns: The comparable form.
    :rtype: object
    """
    if isinstance(value, str):
        return standardize_string(value)
    if isinstance(value, AnswerObject):
        return _standard(dict(value.pairs))
    if isinstance(value, dict):
        pairs = [(str(k), _standard(v)) for k, v in value.items()]
        return (OBJECT_MARKER, tuple(sorted(pairs, key=lambda p: p[0])))
    if isinstance(value, list | tuple):
        return tuple(_standard(v) for v in value)
    return value


def standardize_string(text: str) -> str:
    """
    Remove spaces and `,./-_*^`, lowercase, and turn `'` into `"`.

    :param str text: The text.
    :returns: The comparable text.
    :rtype: str
    """
    return IGNORED_CHARS.sub("", text).lower().replace("'", '"')
