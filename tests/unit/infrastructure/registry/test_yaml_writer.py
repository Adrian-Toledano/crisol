"""Tests for the models.yaml text editor.

The file is ordered constants, functions, then tests.
"""

import tempfile
from pathlib import Path

import pytest

from crisol.domain.errors import ConfigError
from crisol.domain.model_files import MODELSCOPE, Mirror, ModelSource
from crisol.domain.models import (
    EditorRole,
    ModelCapability,
    ModelRole,
    ModelSpec,
    Preset,
)
from crisol.infrastructure.registry.yaml_writer import (
    delete_entry,
    parse_models_text,
    splice_entry,
)

PATH = Path("config/models.yaml")
HEAD = """\
# Header comment.
shared:
  base: "llama-server --port ${PORT}"
  ttl: 900
models:
  # first model
  - alias: a
    id: a
    file: a.gguf
    roles: [chat]
    context_length: 4096
    # note inside a
    flags: [--no-mmap]

  # second model
  - alias: b
    id: b
    file: b.gguf
    roles: [code]
    context_length: 8192
"""
TAIL = "other: 1\n"


def make_spec(runtime_id: str, **changes: object) -> ModelSpec:
    """
    Build a base spec for the tests.

    :param str runtime_id: The id; the alias is the same.
    :param object changes: Fields to override.
    :returns: The spec.
    :rtype: ModelSpec
    """
    values: dict[str, object] = {
        "alias": runtime_id,
        "runtime_id": runtime_id,
        "roles": frozenset({ModelRole.CHAT}),
        "context_length": 4096,
        "file": f"{runtime_id}.gguf",
    }
    values.update(changes)
    return ModelSpec(**values)  # type: ignore[arg-type]


def test_a_new_entry_is_appended_after_the_last_one() -> None:
    """
    A new id is added at the end of the list and the text still parses.

    :returns: None; a pass means the old text is a prefix of the new one.
    :rtype: None
    """
    new = splice_entry(HEAD, make_spec("c"))
    assert new.startswith(HEAD)
    specs, _ = parse_models_text(PATH, new)
    assert [spec.runtime_id for spec in specs] == ["a", "b", "c"]


def test_an_entry_is_appended_before_what_follows_the_list() -> None:
    """
    A key after `models` stays after the new entry.

    :returns: None; a pass means the trailing key is still last.
    :rtype: None
    """
    new = splice_entry(
        "models:\n  - alias: a\n    id: a\n    roles: [chat]\n"
        + TAIL.replace("other", "shared"),
        make_spec("c"),
    )
    assert new.endswith("shared: 1\n")
    assert new.index("id: c") < new.index("shared: 1")


def test_a_replaced_entry_leaves_every_other_line_untouched() -> None:
    """
    Replacing `a` keeps the header, the comments and entry `b` verbatim.

    :returns: None; a pass means only the lines of entry `a` differ.
    :rtype: None
    """
    new = splice_entry(HEAD, make_spec("a", context_length=999))
    assert new.startswith(HEAD[: HEAD.index("  - alias: a")])
    assert new.endswith(HEAD[HEAD.index("\n  # second model") :])
    assert "context_length: 999" in new
    assert "context_length: 4096" not in new


def test_a_replaced_entry_does_not_swallow_the_next_comment() -> None:
    """
    The blank line and comment between entries survive a replace.

    :returns: None; a pass means the comment is still before entry `b`.
    :rtype: None
    """
    new = splice_entry(HEAD, make_spec("a"))
    assert "\n\n  # second model\n  - alias: b" in new


def test_the_last_entry_can_be_replaced() -> None:
    """
    Replacing the last entry works at the end of the file.

    :returns: None; a pass means the id appears once with the new value.
    :rtype: None
    """
    new = splice_entry(HEAD, make_spec("b", context_length=1234))
    specs, _ = parse_models_text(PATH, new)
    assert [s.context_length for s in specs] == [4096, 1234]
    assert new.count("id: b") == 1


def test_an_entry_followed_by_a_top_level_key_is_replaced() -> None:
    """
    The key after the list is not taken as part of the last entry.

    :returns: None; a pass means the key is still there.
    :rtype: None
    """
    text = HEAD + TAIL
    new = splice_entry(text, make_spec("b", context_length=1234))
    assert new.endswith("context_length: 1234\n" + TAIL)


def test_a_flow_style_entry_is_replaced() -> None:
    """
    A one-line `{...}` entry is replaced as a whole.

    :returns: None; a pass means the new value is read back.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - {alias: a, id: a, roles: [chat], context_length: 1}\n"
        "  - {alias: b, id: b, roles: [chat], context_length: 1}\n"
    )
    new = splice_entry(text, make_spec("a", context_length=77))
    specs, _ = parse_models_text(PATH, new)
    assert [s.context_length for s in specs] == [77, 1]


def test_the_indentation_of_the_file_is_followed() -> None:
    """
    A file whose items are not indented gets a not-indented new item.

    :returns: None; a pass means the new dash is in column 0.
    :rtype: None
    """
    text = "models:\n- alias: a\n  id: a\n  roles: [chat]\n"
    new = splice_entry(text, make_spec("c"))
    assert "\n- alias: c\n  id: c\n" in new


def test_every_field_survives_a_round_trip() -> None:
    """
    Source, roles, flags, ttl and presets are written and read back equal.

    :returns: None; a pass means the parsed spec equals the written one.
    :rtype: None
    """
    spec = make_spec(
        "c",
        roles=frozenset({ModelRole.CHAT, ModelRole.CODE}),
        source=ModelSource("Org/Repo", "c.gguf", "v1"),
        flags=("--n-cpu-moe 28", "--no-mmap", "on"),
        ttl=60,
        presets=(
            Preset("long", ("--cache-type-k q4_0",), 32768, 30),
            Preset("flags-only", ("--x",), None),
        ),
    )
    new = splice_entry(HEAD, spec)
    specs, _ = parse_models_text(PATH, new)
    assert specs[-1] == spec


def test_text_that_needs_quotes_is_quoted() -> None:
    """
    A flag with a colon, a comma or a leading star survives.

    :returns: None; a pass means the flags read back unchanged.
    :rtype: None
    """
    flags = ("--a x: y", "--b 1, 2", "*star", "# not a comment")
    new = splice_entry(HEAD, make_spec("c", flags=flags))
    specs, _ = parse_models_text(PATH, new)
    assert specs[-1].flags == flags


@pytest.mark.parametrize(
    "text",
    [
        "shared: {}\n",
        "models: []\n",
        "models: [{alias: a, id: a, roles: [chat]}]\n",
        "- just\n- a list\n",
        "models: [unclosed\n",
    ],
)
def test_a_layout_that_cannot_be_edited_is_refused(text: str) -> None:
    """
    No block list `models` is a ValueError, never a corrupt write.

    :param str text: A file the editor cannot work on.
    :returns: None; a pass means ValueError is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"models|YAML"):
        splice_entry(text, make_spec("c"))


def test_parse_errors_name_the_real_file_not_the_scratch_one() -> None:
    """
    An invalid candidate raises ConfigError that names the given path.

    :returns: None; a pass means the message has the real path only.
    :rtype: None
    """
    with pytest.raises(ConfigError) as error:
        parse_models_text(PATH, "models: []\n")
    assert str(PATH) in str(error.value)
    assert tempfile.gettempdir() not in str(error.value)


def test_a_deleted_entry_leaves_every_other_line_untouched() -> None:
    """
    Deleting `a` removes its lines and the comment right above it; the
    rest and `b` stay verbatim.

    :returns: None; a pass means the new text is the old one without the
        lines of entry `a` and its `# first model` comment.
    :rtype: None
    """
    new = delete_entry(HEAD, "a")
    start = HEAD.index("  # first model")
    end = HEAD.index("\n\n  # second model") + 1
    assert new == HEAD[:start] + HEAD[end:]
    specs, _ = parse_models_text(PATH, new)
    assert [spec.runtime_id for spec in specs] == ["b"]


def test_the_last_entry_can_be_deleted() -> None:
    """
    Deleting the last entry keeps the key that follows the list, and its
    own comment does not stay behind.

    :returns: None; a pass means only `a` is left, the tail is intact and
        `# second model` is gone with its entry.
    :rtype: None
    """
    new = delete_entry(HEAD + TAIL, "b")
    assert new.endswith(
        "    # note inside a\n    flags: [--no-mmap]\n\n" + TAIL
    )
    assert "id: b" not in new
    assert "second model" not in new


def test_a_comment_after_a_blank_line_is_not_taken_with_the_entry() -> None:
    """
    Only the comment lines glued to the entry go; a comment set apart by a
    blank line, stays.

    :returns: None; a pass means `# apart` stays and `# glued` goes.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - alias: a\n    id: a\n    roles: [chat]\n"
        "  # apart\n\n"
        "  # glued\n"
        "  - alias: b\n    id: b\n    roles: [chat]\n"
    )
    new = delete_entry(text, "b")
    assert "glued" not in new
    assert "# apart\n" in new


def test_deleting_an_unknown_id_is_refused() -> None:
    """
    An id that is not in the list is an error, not a silent no-op.

    :returns: None; a pass means ValueError naming the id.
    :rtype: None
    """
    with pytest.raises(ValueError, match="zzz"):
        delete_entry(HEAD, "zzz")


def test_deleting_from_a_flow_list_is_refused() -> None:
    """
    A layout that cannot be edited line by line is refused.

    :returns: None; a pass means ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="block list"):
        delete_entry("models: [{id: a}]\n", "a")


def test_a_crlf_file_keeps_its_line_endings_when_spliced() -> None:
    """
    Replacing and appending in a CRLF file writes CRLF, never a bare LF.

    :returns: None; a pass means the result is the LF result with every
        line ending turned into CRLF.
    :rtype: None
    """
    crlf = HEAD.replace("\n", "\r\n")
    for spec in (make_spec("a", context_length=999), make_spec("c")):
        new = splice_entry(crlf, spec)
        assert new == splice_entry(HEAD, spec).replace("\n", "\r\n")
        assert "\n" not in new.replace("\r\n", "")


def test_a_crlf_file_keeps_its_line_endings_when_an_entry_is_deleted() -> None:
    """
    Deleting from a CRLF file writes CRLF, never a bare LF.

    :returns: None; a pass means the result is the LF result with every
        line ending turned into CRLF.
    :rtype: None
    """
    crlf = (HEAD + TAIL).replace("\n", "\r\n")
    new = delete_entry(crlf, "a")
    assert new == delete_entry(HEAD + TAIL, "a").replace("\n", "\r\n")
    assert "\n" not in new.replace("\r\n", "")


DEEPER = (
    "models:\n"
    "  - alias: a\n"
    "    id: a\n"
    "    roles: [chat]\n"
    "    # note deeper than the dash\n"
    "\n"
    "  - alias: b\n"
    "    id: b\n"
    "    roles: [chat]\n"
)
ALIASED = (
    "models:\n"
    "  - alias: friendly\n"
    "    id: x\n"
    "    roles: [chat]\n"
    "  - alias: b\n"
    "    id: b\n"
    "    roles: [chat]\n"
)


def test_a_comment_deeper_than_the_dash_belongs_to_the_entry() -> None:
    """
    A comment indented under the entry's fields goes with the entry, when
    it is replaced and when it is deleted.

    :returns: None; a pass means the note is gone in both results and `b`
        is untouched.
    :rtype: None
    """
    replaced = splice_entry(DEEPER, make_spec("a", context_length=7))
    deleted = delete_entry(DEEPER, "a")
    assert "deeper than the dash" not in replaced
    assert "deeper than the dash" not in deleted
    assert replaced.endswith(
        "\n\n  - alias: b\n    id: b\n    roles: [chat]\n"
    )
    assert deleted == "models:\n\n  - alias: b\n    id: b\n    roles: [chat]\n"


def test_a_last_entry_without_a_final_newline_can_be_edited() -> None:
    """
    A file that does not end with a newline is replaced and deleted, and
    the result ends with one.

    :returns: None; a pass means both results parse and end with a newline.
    :rtype: None
    """
    text = HEAD.rstrip("\n")
    replaced = splice_entry(text, make_spec("b", context_length=7))
    deleted = delete_entry(text, "b")
    assert replaced.endswith("\n")
    assert deleted.endswith("\n")
    specs, _ = parse_models_text(PATH, replaced)
    assert [s.context_length for s in specs] == [4096, 7]
    specs, _ = parse_models_text(PATH, deleted)
    assert [s.runtime_id for s in specs] == ["a"]


def test_an_entry_is_found_by_its_id_not_its_alias() -> None:
    """
    An entry whose alias differs from its id is replaced and deleted by id.

    :returns: None; a pass means `x` is edited, `friendly` is not an id.
    :rtype: None
    """
    spec = make_spec("x", alias="renamed", context_length=7)
    replaced = splice_entry(ALIASED, spec)
    specs, _ = parse_models_text(PATH, replaced)
    assert [(s.alias, s.runtime_id) for s in specs] == [
        ("renamed", "x"),
        ("b", "b"),
    ]
    deleted = delete_entry(ALIASED, "x")
    assert "friendly" not in deleted
    with pytest.raises(ValueError, match="friendly"):
        delete_entry(ALIASED, "friendly")


def test_several_roles_are_written_sorted_in_one_flow_list() -> None:
    """
    The roles line is exactly `roles: [chat, code]`.

    :returns: None; a pass means that line is in the text.
    :rtype: None
    """
    spec = make_spec("c", roles=frozenset({ModelRole.CODE, ModelRole.CHAT}))
    assert "    roles: [chat, code]\n" in splice_entry(HEAD, spec)


def test_a_preset_with_no_fields_is_written_and_read_back() -> None:
    """
    A preset that changes nothing is written as an empty mapping.

    :returns: None; a pass means the parsed spec equals the written one.
    :rtype: None
    """
    spec = make_spec("c", presets=(Preset("plain", (), None, None),))
    new = splice_entry(HEAD, spec)
    assert "plain: {}" in new
    specs, _ = parse_models_text(PATH, new)
    assert specs[-1] == spec


def test_editor_roles_and_capabilities_survive_a_splice() -> None:
    """
    A spec with editor roles and capabilities is written with them, so a
    `model set` of that entry does not drop them, and the other entries
    stay untouched.

    :returns: None; a pass means the parsed spec equals the written one and
        the first entry's lines are unchanged.
    :rtype: None
    """
    spec = make_spec(
        "c",
        editor_roles=(EditorRole.EDIT, EditorRole.CHAT),
        capabilities=(ModelCapability.TOOL_USE,),
    )
    added = splice_entry(HEAD, spec)
    replaced = splice_entry(added, spec)
    specs, _ = parse_models_text(PATH, replaced)
    assert specs[-1] == spec
    assert replaced == added
    assert delete_entry(added, "c") == HEAD


def test_default_editor_fields_are_not_written() -> None:
    """
    An entry with the defaults gets no editor keys, so existing files do
    not change on `model set`.

    :returns: None; a pass means the new text has no editor key.
    :rtype: None
    """
    new = splice_entry(HEAD, make_spec("c"))
    assert "editor_roles" not in new
    assert "capabilities" not in new


def test_empty_capabilities_survive_a_splice_and_a_second_one() -> None:
    """
    An explicit opt-out is written as `capabilities: []`, read back as an
    empty tuple, and a second splice leaves the text unchanged.

    :returns: None; a pass means the parsed spec has () and the text is
        stable.
    :rtype: None
    """
    spec = make_spec("c", capabilities=())
    added = splice_entry(HEAD, spec)
    assert "capabilities: []" in added
    assert splice_entry(added, spec) == added
    specs, _ = parse_models_text(PATH, added)
    assert specs[-1].capabilities == ()


def test_absent_capabilities_are_not_written_and_read_back_as_none() -> None:
    """
    A spec with capabilities None gets no key and parses back to None.

    :returns: None; a pass means no key is written and None is read.
    :rtype: None
    """
    added = splice_entry(HEAD, make_spec("c"))
    specs, _ = parse_models_text(PATH, added)
    assert specs[-1].capabilities is None


def test_a_pin_and_mirrors_survive_a_round_trip() -> None:
    """
    The writer keeps `sha256` and `mirrors` of a source.

    :returns: None; a pass means both read back as written.
    :rtype: None
    """
    source = ModelSource(
        "Org/Repo",
        "c.gguf",
        "v1",
        sha256="cd" * 32,
        mirrors=(Mirror(MODELSCOPE, "Other/Repo", "master"),),
    )
    new = splice_entry(HEAD, make_spec("c", source=source))
    specs, _ = parse_models_text(PATH, new)
    back = specs[-1].source
    assert back is not None
    assert back.sha256 == "cd" * 32
    assert back.mirrors == source.mirrors


def test_a_source_without_a_pin_writes_no_sha256_key() -> None:
    """
    An old source stays as it was: no new key appears.

    :returns: None; a pass means the text has no `sha256` or `mirrors`.
    :rtype: None
    """
    source = ModelSource("Org/Repo", "c.gguf")
    new = splice_entry(HEAD, make_spec("c", source=source))
    assert "sha256" not in new
    assert "mirrors" not in new


def test_a_pin_is_always_written_quoted() -> None:
    """
    A pin of digits only never turns into a number on the way back.

    :returns: None; a pass means the text has the pin in double quotes and
        it reads back as the same text.
    :rtype: None
    """
    for pin in ("1" * 64, "ab" * 32, "0" * 64):
        source = ModelSource("Org/Repo", "c.gguf", "v1", sha256=pin)
        new = splice_entry(HEAD, make_spec("c", source=source))
        assert f'sha256: "{pin}"' in new
        specs, _ = parse_models_text(PATH, new)
        back = specs[-1].source
        assert back is not None
        assert back.sha256 == pin


def test_a_long_text_stays_on_one_line() -> None:
    """
    A value longer than the default YAML width is not wrapped.

    :returns: None; a pass means the alias is one line, as given.
    :rtype: None
    """
    alias = "word " * 40 + "end"
    new = splice_entry(HEAD, make_spec("c", alias=alias))
    assert f"alias: {alias}\n" in new


def test_non_ascii_text_is_written_as_it_is() -> None:
    """
    An accented alias is not turned into an escape sequence.

    :returns: None; a pass means the plain text is in the file.
    :rtype: None
    """
    new = splice_entry(HEAD, make_spec("c", alias="café"))
    assert "alias: café\n" in new


def test_a_source_is_written_in_one_flow_line_in_key_order() -> None:
    """
    The source mapping keeps its key order and is never wrapped.

    :returns: None; a pass means the exact line is in the text.
    :rtype: None
    """
    long_repo = "Org/" + "r" * 100
    source = ModelSource(long_repo, "c.gguf", "v1")
    new = splice_entry(HEAD, make_spec("c", source=source))
    line = f"source: {{repo: {long_repo}, file: c.gguf, revision: v1}}\n"
    assert line in new


def test_a_pin_and_mirrors_are_written_in_a_fixed_layout() -> None:
    """
    The pin comes after the revision, and mirrors keep their order.

    :returns: None; a pass means the exact flow text is in the file.
    :rtype: None
    """
    source = ModelSource(
        "Org/Repo",
        "c.gguf",
        "v1",
        sha256="1" * 64,
        mirrors=(Mirror(MODELSCOPE, "Other/Repo", "master"),),
    )
    new = splice_entry(HEAD, make_spec("c", source=source))
    expected = (
        "source: {repo: Org/Repo, file: c.gguf, revision: v1, "
        f'sha256: "{"1" * 64}", mirrors: {{{MODELSCOPE}: '
        "{repo: Other/Repo, revision: master}}}\n"
    )
    assert expected in new


def test_a_one_line_entry_keeps_the_blank_line_after_it() -> None:
    """
    The blank line between a one-line entry and the next one is kept.

    :returns: None; a pass means the blank line is still there.
    :rtype: None
    """
    text = (
        "models:\n"
        "  - {alias: a, id: a, roles: [chat], context_length: 1}\n"
        "\n"
        "  - {alias: b, id: b, roles: [chat], context_length: 1}\n"
    )
    new = splice_entry(text, make_spec("a", context_length=77))
    lines = new.splitlines()
    assert lines[len(lines) - 2] == ""
    assert lines[-1].startswith("  - {alias: b")


def test_replacing_the_first_of_three_entries_keeps_the_second() -> None:
    """
    Replacing an entry stops at the entry that follows it.

    :returns: None; a pass means entries b and c are the same as before.
    :rtype: None
    """
    text = HEAD + "  - alias: c\n    id: c\n    roles: [chat]\n"
    new = splice_entry(text, make_spec("a", context_length=77))
    specs, _ = parse_models_text(PATH, new)
    assert [s.runtime_id for s in specs] == ["a", "b", "c"]
    assert new.endswith(text[text.index("  # second model") :])


def test_a_list_that_is_not_a_block_names_the_problem() -> None:
    """
    The refusal says what layout is needed.

    :returns: None; a pass means the message mentions the block list.
    :rtype: None
    """
    with pytest.raises(ValueError, match="block list"):
        splice_entry("models: [{alias: a}]\n", make_spec("c"))
