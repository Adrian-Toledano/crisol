"""Edit `config/models.yaml` as text, keeping what is not touched.

`YamlModelRegistry` stays read-only (ADR-0024). This module changes the
text of one `models` entry at a time: it finds the entry's lines with the
YAML parser's position marks, then replaces them, deletes them or appends
a new entry after the last one. Every other line, including comments, the
`shared` block and the other entries, is kept byte for byte, line endings
included (CRLF files stay CRLF). The comments inside a replaced entry
are lost, because the entry is written again from its spec.
No dependency beyond PyYAML is used (no ruamel.yaml, ADR-0024).

The file is ordered constants, classes, then functions.
"""

import tempfile
from pathlib import Path

import yaml

from crisol.domain.errors import ConfigError
from crisol.domain.model_files import ModelSource
from crisol.domain.models import (
    DEFAULT_EDITOR_ROLES,
    ModelSpec,
    Preset,
    SharedSettings,
)
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

WIDE = 10**6
SEQUENCE_ERROR = "'models' must be a block list (one '- ' item per model)"


class QuotedText(str):
    """
    Text that is always written in double quotes.

    A digest of digits only must not be read back as a number.
    """


class FlowDumper(yaml.SafeDumper):
    """
    A safe YAML dumper that writes `QuotedText` in double quotes.
    """


def parse_models_text(
    path: Path, text: str
) -> tuple[tuple[ModelSpec, ...], SharedSettings]:
    """
    Parse and validate a models file text without writing it.

    :param Path path: The real file, only used in error messages.
    :param str text: The candidate content.
    :returns: The base specs and the shared settings.
    :rtype: tuple[tuple[ModelSpec, ...], SharedSettings]
    :raises ConfigError: If the text is not a valid models file.
    """
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory) / path.name
        scratch.write_text(text, encoding="utf-8")
        try:
            registry = YamlModelRegistry(scratch)
        except ConfigError as error:
            raise ConfigError(
                str(error).replace(str(scratch), str(path))
            ) from error
    return registry.list(), registry.shared


def splice_entry(text: str, spec: ModelSpec) -> str:
    """
    Put a base spec into the text: replace its entry or append one.

    :param str text: The models file content.
    :param ModelSpec spec: The base spec, with its presets.
    :returns: The new content. An entry is matched by its `id`.
    :rtype: str
    :raises ValueError: If the text has no block list `models`.
    """
    lines = text.splitlines()
    items = model_items(text)
    position = matching_index(items, spec.runtime_id)
    index = len(items) - 1 if position is None else position
    start, end, indent = item_span(lines, items, index)
    if position is None:
        start = end
    lines[start:end] = emit_entry(spec, indent)
    return join_lines(lines, text)


def delete_entry(text: str, runtime_id: str) -> str:
    """
    Remove the entry with the given `id` from the text.

    The entry's own lines go, and so do the comment lines right above it
    (no blank line between, same column as its dash), which describe it.
    The other entries and the rest of the file are kept byte for byte.

    :param str text: The models file content.
    :param str runtime_id: The `id` of the base entry to delete.
    :returns: The new content.
    :rtype: str
    :raises ValueError: If the text has no block list `models`, or no
        entry has that id.
    """
    lines = text.splitlines()
    items = model_items(text)
    position = matching_index(items, runtime_id)
    if position is None:
        raise ValueError(f"no entry with id {runtime_id!r}")
    start, end, indent = item_span(lines, items, position)
    start = comment_start(lines, start, indent)
    del lines[start:end]
    return join_lines(lines, text)


def model_items(text: str) -> list[yaml.Node]:
    """
    Find the nodes of the `models` list.

    :param str text: The models file content.
    :returns: One node per item, not empty.
    :rtype: list[yaml.Node]
    :raises ValueError: If the text is not YAML or has no block list
        `models` with items.
    """
    try:
        root = yaml.compose(text)
    except yaml.YAMLError as error:
        raise ValueError(f"not valid YAML: {error}") from error
    if not isinstance(root, yaml.MappingNode):
        raise ValueError(SEQUENCE_ERROR)
    for key, value in root.value:
        if key.value == "models":
            return block_items(value)
    raise ValueError(SEQUENCE_ERROR)


def block_items(node: yaml.Node) -> list[yaml.Node]:
    """
    Take the items of a block sequence node.

    :param yaml.Node node: The value of `models`.
    :returns: The item nodes.
    :rtype: list[yaml.Node]
    :raises ValueError: If it is not a non-empty block sequence.
    """
    if not isinstance(node, yaml.SequenceNode) or node.flow_style:
        raise ValueError(SEQUENCE_ERROR)
    if not node.value:
        raise ValueError(SEQUENCE_ERROR)
    return list(node.value)


def matching_index(items: list[yaml.Node], runtime_id: str) -> int | None:
    """
    Find the item whose `id` is the given one.

    :param list[yaml.Node] items: The item nodes.
    :param str runtime_id: The id to look for.
    :returns: The position, or None.
    :rtype: int | None
    """
    for index, item in enumerate(items):
        if item_id(item) == runtime_id:
            return index
    return None


def item_id(item: yaml.Node) -> str | None:
    """
    Read the `id` of an item node.

    :param yaml.Node item: One item of `models`.
    :returns: The id text, or None when the item has none.
    :rtype: str | None
    """
    if not isinstance(item, yaml.MappingNode):
        return None
    for key, value in item.value:
        if key.value == "id" and isinstance(value, yaml.ScalarNode):
            return str(value.value)
    return None


def item_span(
    lines: list[str], items: list[yaml.Node], index: int
) -> tuple[int, int, int]:
    """
    Find the lines of one item.

    The span starts at the item's `- ` line and stops before the next item
    or the next top-level key. Trailing blank lines and comments that are
    not indented deeper than the dash belong to what follows, not to the
    item.

    :param list[str] lines: The file lines.
    :param list[yaml.Node] items: The item nodes.
    :param int index: Which item.
    :returns: The first line, the line after the last, and the dash
        column.
    :rtype: tuple[int, int, int]
    """
    start = items[index].start_mark.line
    indent = len(lines[start]) - len(lines[start].lstrip(" "))
    end = limit_line(items, index)
    while end > start + 1 and is_outside(lines[end - 1], indent):
        end -= 1
    return start, end, indent


def limit_line(items: list[yaml.Node], index: int) -> int:
    """
    Find the line where the scan for an item's end must stop.

    :param list[yaml.Node] items: The item nodes.
    :param int index: Which item.
    :returns: The first line of the next item, or the line after the last
        item's end.
    :rtype: int
    """
    if index + 1 < len(items):
        return int(items[index + 1].start_mark.line)
    mark = items[index].end_mark
    return int(mark.line if mark.column == 0 else mark.line + 1)


def is_outside(line: str, dash_column: int) -> bool:
    """
    Tell whether a trailing line is not part of the item.

    :param str line: A line after the item's last value.
    :param int dash_column: The column of the item's `- `.
    :returns: True for a blank line or a comment at or left of the dash.
    :rtype: bool
    """
    stripped = line.strip()
    if not stripped:
        return True
    indent = len(line) - len(line.lstrip(" "))
    return stripped.startswith("#") and indent <= dash_column


def comment_start(lines: list[str], start: int, indent: int) -> int:
    """
    Move a start line up over the comment lines glued to the item.

    :param list[str] lines: The file lines.
    :param int start: The item's `- ` line.
    :param int indent: The column of the item's `- `.
    :returns: The first line of the comment block right above `start`, or
        `start` when there is none.
    :rtype: int
    """
    prefix = " " * indent + "#"
    while start > 0 and lines[start - 1].startswith(prefix):
        start -= 1
    return start


def emit_entry(spec: ModelSpec, indent: int) -> list[str]:
    """
    Write a base spec as the lines of a list item.

    :param ModelSpec spec: The base spec.
    :param int indent: The column of the `- `.
    :returns: The lines, without newlines.
    :rtype: list[str]
    """
    first, *rest = entry_fields(spec)
    pad = " " * indent
    return [f"{pad}- {first}", *(f"{pad}  {line}" for line in rest)]


def entry_fields(spec: ModelSpec) -> list[str]:
    """
    Write the fields of a base spec, one `key: value` per line.

    :param ModelSpec spec: The base spec.
    :returns: The lines, relative to the item's key column.
    :rtype: list[str]
    """
    lines = [f"alias: {scalar(spec.alias)}", f"id: {scalar(spec.runtime_id)}"]
    if spec.file is not None:
        lines.append(f"file: {scalar(spec.file)}")
    if spec.source is not None:
        lines.append(f"source: {flow(source_fields(spec.source))}")
    roles = sorted(role.value for role in spec.roles)
    lines.append(f"roles: {flow(roles)}")
    lines.extend(number_lines(spec.context_length, spec.ttl))
    lines.extend(flag_lines(spec.flags))
    lines.extend(editor_lines(spec))
    lines.extend(preset_lines(spec.presets))
    return lines


def source_fields(source: ModelSource) -> dict[str, object]:
    """
    Give the keys of a source for the file; a pin or mirrors only if set.

    :param ModelSource source: The source.
    :returns: `repo`, `file` and `revision`, then `sha256` and `mirrors`
        when the source has them.
    :rtype: dict[str, object]
    """
    fields: dict[str, object] = {
        "repo": source.repo,
        "file": source.file,
        "revision": source.revision,
    }
    if source.sha256 is not None:
        fields["sha256"] = QuotedText(source.sha256)
    if source.mirrors:
        fields["mirrors"] = {
            mirror.provider: {
                "repo": mirror.repo,
                "revision": mirror.revision,
            }
            for mirror in source.mirrors
        }
    return fields


def editor_lines(spec: ModelSpec) -> list[str]:
    """
    Write `editor_roles` when it differs from the default and
    `capabilities` when it is not None (`[]` is an opt-out), so an edit of
    an entry keeps them.

    :param ModelSpec spec: The base spec.
    :returns: Zero, one or two lines.
    :rtype: list[str]
    """
    lines: list[str] = []
    if spec.editor_roles != DEFAULT_EDITOR_ROLES:
        roles = [role.value for role in spec.editor_roles]
        lines.append(f"editor_roles: {flow(roles)}")
    if spec.capabilities is not None:
        found = [capability.value for capability in spec.capabilities]
        lines.append(f"capabilities: {flow(found)}")
    return lines


def number_lines(context_length: int | None, ttl: int | None) -> list[str]:
    """
    Write `context_length` and `ttl` when they are set.

    :param int | None context_length: The context, or None.
    :param int | None ttl: The ttl, or None.
    :returns: Zero, one or two lines.
    :rtype: list[str]
    """
    pairs = (("context_length", context_length), ("ttl", ttl))
    return [f"{key}: {value}" for key, value in pairs if value is not None]


def flag_lines(flags: tuple[str, ...]) -> list[str]:
    """
    Write a `flags` block, one flag per line.

    :param tuple[str, ...] flags: The raw flags.
    :returns: The lines; none when there are no flags.
    :rtype: list[str]
    """
    if not flags:
        return []
    return ["flags:", *(f"  - {scalar(flag)}" for flag in flags)]


def preset_lines(presets: tuple[Preset, ...]) -> list[str]:
    """
    Write a `presets` block.

    :param tuple[Preset, ...] presets: The presets.
    :returns: The lines; none when there are no presets.
    :rtype: list[str]
    """
    if not presets:
        return []
    lines = ["presets:"]
    for preset in presets:
        body = number_lines(preset.context_length, preset.ttl)
        body.extend(flag_lines(preset.flags))
        lines.append(f"  {scalar(preset.name)}:" + ("" if body else " {}"))
        lines.extend(f"    {line}" for line in body)
    return lines


def scalar(value: str) -> str:
    """
    Write one text value as a YAML scalar, quoted only when needed.

    :param str value: The text.
    :returns: The scalar, on one line.
    :rtype: str
    """
    text = yaml.safe_dump(value, width=WIDE, allow_unicode=True)
    return text.removesuffix("\n").removesuffix("\n...")


def flow(value: object) -> str:
    """
    Write a list or mapping of text in flow style on one line.

    :param object value: The list or mapping.
    :returns: For example `[chat, code]` or `{repo: a, file: b}`.
    :rtype: str
    """
    text = yaml.dump(
        value,
        Dumper=flow_dumper(),
        default_flow_style=True,
        sort_keys=False,
        width=WIDE,
        allow_unicode=True,
    )
    return text.strip()


def flow_dumper() -> type[FlowDumper]:
    """
    Give the flow dumper with the `QuotedText` representer registered.

    :returns: The dumper class.
    :rtype: type[FlowDumper]
    """
    FlowDumper.add_representer(QuotedText, represent_quoted)
    return FlowDumper


def represent_quoted(dumper: yaml.SafeDumper, data: QuotedText) -> yaml.Node:
    """
    Turn a `QuotedText` into a double-quoted YAML scalar.

    :param yaml.SafeDumper dumper: The dumper.
    :param QuotedText data: The text.
    :returns: The scalar node.
    :rtype: yaml.Node
    """
    string_tag = "tag:yaml.org,2002:str"
    double_quoted = '"'
    return dumper.represent_scalar(string_tag, str(data), style=double_quoted)


def join_lines(lines: list[str], original: str) -> str:
    """
    Join lines with the line ending the original text uses.

    :param list[str] lines: The lines, without line endings.
    :param str original: The text the lines came from.
    :returns: The text, ending with one line ending. It uses CRLF when
        the original has CRLF, else LF.
    :rtype: str
    """
    ending = "\r\n" if "\r\n" in original else "\n"
    return ending.join(lines) + ending
