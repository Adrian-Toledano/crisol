"""Tests for the `model list` table.

The file is ordered constants, functions, then tests.
"""

from crisol.application.model_catalog import ModelCatalog
from crisol.application.model_list import format_size, render_list
from crisol.domain.model_files import ModelFile
from crisol.domain.models import ModelRole, ModelSpec, Preset, SharedSettings
from crisol.domain.sizes import GIB


def make_catalog() -> ModelCatalog:
    """
    Build a catalog: one model with a preset and one with no file.

    :returns: The catalog.
    :rtype: ModelCatalog
    """
    preset = Preset("long", (), 32768, 300)
    base = ModelSpec(
        alias="a",
        runtime_id="a",
        roles=frozenset({ModelRole.CHAT, ModelRole.CODE}),
        context_length=16384,
        file="a.gguf",
        ttl=600,
        presets=(preset,),
    )
    bare = ModelSpec("b", "b", frozenset({ModelRole.CRITIC}), None)
    return ModelCatalog((base, bare), SharedSettings(ttl=900))


def test_the_table_has_a_header_and_one_row_per_entry() -> None:
    """
    One header line, then a row for each base and each preset, in order.

    :returns: Nothing. Passes when the first cell of each line is as
        expected.
    :rtype: None
    """
    files = (ModelFile("a.gguf", 2 * GIB),)
    lines = render_list(make_catalog(), files).splitlines()
    firsts = [line.split()[0] for line in lines]
    assert firsts == ["ID", "a", "a:long", "b"]


def test_the_default_model_comes_first_and_is_marked() -> None:
    """
    The default alias is listed first, with its presets, marked `(default)`.

    :returns: Nothing. Passes when `b` leads, only it is marked, and the
        rest keep their order.
    :rtype: None
    """
    text = render_list(make_catalog(), (), default_model="b")
    lines = text.splitlines()
    assert [line.split()[0] for line in lines] == ["ID", "b", "a", "a:long"]
    assert lines[1].split()[1] == "(default)"
    assert text.count("(default)") == 1


def test_a_default_that_is_not_registered_changes_nothing() -> None:
    """
    An unknown default alias leaves the order and marks no row.

    :returns: Nothing. Passes when the table equals the one with no default.
    :rtype: None
    """
    plain = render_list(make_catalog(), ())
    assert render_list(make_catalog(), (), default_model="zzz") == plain


def test_a_row_shows_file_size_context_roles_and_ttl() -> None:
    """
    The base row carries every column; the preset row its own context/ttl.

    :returns: Nothing. Passes when the cells of both rows are as expected.
    :rtype: None
    """
    files = (ModelFile("a.gguf", 2 * GIB),)
    lines = render_list(make_catalog(), files).splitlines()
    assert lines[1].split() == [
        "a",
        "present",
        "2.0",
        "GiB",
        "16384",
        "chat,code",
        "600",
    ]
    assert lines[2].split()[4:] == ["32768", "chat,code", "300"]


def test_missing_unset_and_inherited_ttl_are_shown() -> None:
    """
    A missing file says so with no size; no file name says unset; with no
    model ttl the shared one applies.

    :returns: Nothing. Passes when the cells are as expected.
    :rtype: None
    """
    lines = render_list(make_catalog(), ()).splitlines()
    assert lines[1].split()[1:3] == ["missing", "-"]
    assert lines[3].split() == ["b", "unset", "-", "-", "critic", "900"]


def test_a_ttl_with_no_source_is_none() -> None:
    """
    With no ttl on the model or in shared, the cell says none.

    :returns: Nothing. Passes when the last cell is "none".
    :rtype: None
    """
    catalog = ModelCatalog(make_catalog().specs, SharedSettings())
    lines = render_list(catalog, ()).splitlines()
    assert lines[3].split()[-1] == "none"


def test_columns_are_aligned() -> None:
    """
    Every column starts at the same offset on every line.

    :returns: Nothing. Passes when the "FILE" header offset equals the file
        cell offset of each row.
    :rtype: None
    """
    lines = render_list(make_catalog(), ()).splitlines()
    offset = lines[0].index("FILE")
    for line in lines[1:]:
        assert line[offset - 1] == " "
        assert line[offset] != " "


def test_format_size_picks_a_unit() -> None:
    """
    Sizes use MiB below one GiB and GiB from there, one decimal.

    :returns: Nothing. Passes when each size is formatted as expected.
    :rtype: None
    """
    assert format_size(512 * 2**20) == "512.0 MiB"
    assert format_size(int(4.5 * GIB)) == "4.5 GiB"


def test_roles_are_sorted_in_the_row() -> None:
    """
    Roles are listed alphabetically, whatever the set order is.

    :returns: Nothing. Passes when three roles read chat,code,critic.
    :rtype: None
    """
    roles = frozenset({ModelRole.CRITIC, ModelRole.CODE, ModelRole.CHAT})
    spec = ModelSpec("m", "m", roles, None)
    text = render_list(ModelCatalog((spec,), SharedSettings()), ())
    assert text.splitlines()[1].split()[-2] == "chat,code,critic"


def test_lines_have_no_trailing_spaces() -> None:
    """
    The last column is not padded.

    :returns: Nothing. Passes when no line ends with a space, though the
        ttl cells differ in width.
    :rtype: None
    """
    catalog = ModelCatalog(make_catalog().specs, SharedSettings())
    lines = render_list(catalog, ()).splitlines()
    assert lines[-1].endswith("none")
    assert lines[1].endswith("600")
    assert all(line == line.rstrip() for line in lines)
