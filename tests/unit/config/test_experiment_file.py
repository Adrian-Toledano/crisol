"""Tests for loading a tuning experiment file.

The file is ordered constants, functions, then tests.
"""

import hashlib
import re
from pathlib import Path

import pytest

from crisol.config.experiment_file import load_experiment
from crisol.domain.errors import ConfigError
from crisol.domain.tuning import (
    Comparator,
    Design,
    DesignType,
    FactorKind,
    Goal,
    Guard,
    Measurement,
    RunSetting,
    Scale,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
SHIPPED = REPO_ROOT / "config" / "tune" / "ctx-kv-batch.yaml"
EXAMPLE = """\
name: demo
model: qwen3-1.7b-q8_0
task: chat
seed: 7
factors:
  - {name: ctx, kind: numeric, key: context_length, low: 2048,
     high: 8192, scale: log}
  - name: kv_type
    kind: categorical
    levels:
      f16: ["--cache-type-k f16", "--cache-type-v f16"]
      q8_0: ["--cache-type-k q8_0"]
responses: [gen_tps, vram_used_mb]
objective:
  maximize: gen_tps
design: {type: full, center_points: 1, replicates: 3, block: replicate}
measurement:
  case: long
  max_tokens: 256
  requests: 2
  warmup_requests: 0
  sample_every_s: 0.5
  cooldown: {gpu_temp_c: 50, timeout_s: 60}
  abort_if_foreign_gpu_mb_over: 100
  block_minutes: 10
guard:
  eval: ifeval
  test: sign
"""


def write(tmp_path: Path, text: str) -> Path:
    """
    Write `text` as an experiment file.

    :param Path tmp_path: An existing directory.
    :param str text: The YAML content.
    :returns: The file.
    :rtype: Path
    """
    path = tmp_path / "exp.yaml"
    path.write_text(text)
    return path


def test_loads_every_section(tmp_path: Path) -> None:
    """
    Check the sections become the domain values.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means each section was mapped.
    :rtype: None
    """
    experiment = load_experiment(write(tmp_path, EXAMPLE))
    ctx, kv = experiment.factors
    assert (experiment.name, experiment.seed) == ("demo", 7)
    assert experiment.responses == ("gen_tps", "vram_used_mb")
    assert (ctx.kind, ctx.key, ctx.scale) == (
        FactorKind.NUMERIC,
        "context_length",
        Scale.LOG,
    )
    assert (ctx.low, ctx.high) == (2048, 8192)
    assert [level.name for level in kv.levels] == ["f16", "q8_0"]
    assert kv.levels[0].flags == (
        "--cache-type-k f16",
        "--cache-type-v f16",
    )
    assert experiment.objective.goal is Goal.MAXIMIZE
    assert experiment.objective.response == "gen_tps"
    assert experiment.design.type is DesignType.FULL
    assert experiment.design.replicates == 3
    assert experiment.measurement.cooldown_gpu_temp_c == 50
    assert experiment.measurement.cooldown_timeout_s == 60
    assert experiment.guard.suite == "ifeval"
    assert experiment.baseline is None


def test_limits_are_parsed_from_text(tmp_path: Path) -> None:
    """
    Check "<= 7000" and ">= 20" become comparator and bound.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means both limits were parsed.
    :rtype: None
    """
    text = EXAMPLE.replace(
        "  maximize: gen_tps\n",
        '  maximize: gen_tps\n  limits: {vram_used_mb: "<= 7000.5",'
        ' gen_tps: ">=20"}\n',
    )
    limits = load_experiment(write(tmp_path, text)).objective.limits
    assert [(x.response, x.comparator, x.bound) for x in limits] == [
        ("vram_used_mb", Comparator.LE, 7000.5),
        ("gen_tps", Comparator.GE, 20.0),
    ]


@pytest.mark.parametrize("bad", ["< 7000", "7000", "<= abc", "<= ", ">= 1 2"])
def test_a_malformed_limit_names_the_response(
    tmp_path: Path, bad: str
) -> None:
    """
    Check a limit text that is not "<= number" is refused.

    :param Path tmp_path: A temporary directory.
    :param str bad: A malformed limit text.
    :returns: None; a pass means ConfigError names the response.
    :rtype: None
    """
    text = EXAMPLE.replace(
        "  maximize: gen_tps\n",
        f'  maximize: gen_tps\n  limits: {{vram_used_mb: "{bad}"}}\n',
    )
    with pytest.raises(ConfigError, match="vram_used_mb"):
        load_experiment(write(tmp_path, text))


def load_text(tmp_path: Path, text: str) -> None:
    """
    Load `text` and discard the result.

    :param Path tmp_path: An existing directory.
    :param str text: The YAML content.
    :returns: Nothing.
    :rtype: None
    """
    load_experiment(write(tmp_path, text))


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("seed: 7\n", "seed: 7\nsede: 1\n", "sede"),
        ("  case: long\n", "  case: long\n  requestz: 1\n", "requestz"),
        ("  test: sign\n", "  test: sign\n  items_: 1\n", "items_"),
        ("block: replicate}", "block: replicate, x: 1}", "x"),
        ("timeout_s: 60}", "timeout_s: 60, y: 1}", "y"),
        ("scale: log}", "scale: log, zed: 1}", "zed"),
        (
            "  maximize: gen_tps\n",
            "  maximize: gen_tps\n  extra: 1\n",
            "extra",
        ),
    ],
)
def test_an_unknown_key_is_refused_by_name(
    tmp_path: Path, old: str, new: str, field: str
) -> None:
    """
    Check an unknown key in any section is refused with its name.

    :param Path tmp_path: A temporary directory.
    :param str old: The text to replace in the example.
    :param str new: The replacement that adds an unknown key.
    :param str field: The key the message must name.
    :returns: None; a pass means ConfigError names the key.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=field):
        load_text(tmp_path, EXAMPLE.replace(old, new))


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("seed: 7\n", "", "seed"),
        ("  case: long\n", "", "measurement"),
        ("seed: 7\n", "seed: abc\n", "seed"),
        ("replicates: 3", "replicates: 0", "design"),
        ("type: full", "type: wide", "design.type"),
        ("kind: numeric", "kind: weird", "factors[0].kind"),
        ("responses: [gen_tps,", "responses: [nope,", "nope"),
        (
            "responses: [gen_tps, vram_used_mb]",
            "responses: [vram_used_mb]",
            "objective",
        ),
        (
            "maximize: gen_tps",
            "maximize: gen_tps\n  minimize: gen_tps",
            "objective",
        ),
        ("  maximize: gen_tps\n", "  limits: {}\n", "objective"),
        ("  eval: ifeval", "  eval: nope", "guard"),
        ('      q8_0: ["--cache-type-k q8_0"]\n', "", "factors[1]"),
    ],
)
def test_an_invalid_value_names_the_field(
    tmp_path: Path, old: str, new: str, field: str
) -> None:
    """
    Check a missing or invalid value is refused naming the field.

    :param Path tmp_path: A temporary directory.
    :param str old: The text to replace in the example.
    :param str new: The replacement that breaks it.
    :param str field: The field the message must name.
    :returns: None; a pass means ConfigError names the field.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=re.escape(field)):
        load_text(tmp_path, EXAMPLE.replace(old, new))


def test_a_missing_file_and_bad_yaml_are_config_errors(
    tmp_path: Path,
) -> None:
    """
    Check an absent file and broken YAML raise ConfigError.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means both raise ConfigError.
    :rtype: None
    """
    with pytest.raises(ConfigError, match="cannot read"):
        load_experiment(tmp_path / "absent.yaml")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_text(tmp_path, "a: [1,")
    with pytest.raises(ConfigError, match="mapping"):
        load_text(tmp_path, "- 1\n")


def test_the_hash_is_the_sha256_of_the_file_bytes(tmp_path: Path) -> None:
    """
    Check the hash follows the bytes, so a changed file is a new one.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the digest matches and changes with a
        one-character edit.
    :rtype: None
    """
    path = write(tmp_path, EXAMPLE)
    first = load_experiment(path)
    assert first.file_hash == hashlib.sha256(EXAMPLE.encode()).hexdigest()
    path.write_text(EXAMPLE.replace("seed: 7", "seed: 8"))
    assert load_experiment(path).file_hash != first.file_hash


def test_the_shipped_example_file_loads() -> None:
    """
    Check `config/tune/ctx-kv-batch.yaml` is a valid experiment.

    :returns: None; a pass means it loads with its three factors, five
        responses and two limits.
    :rtype: None
    """
    experiment = load_experiment(SHIPPED)
    assert experiment.factor_names == ("ctx", "ubatch", "kv_type")
    assert len(experiment.responses) == 5
    assert len(experiment.objective.limits) == 2
    assert experiment.model == "qwen3-1.7b-q8_0"


def test_the_shipped_limit_clears_a_desktop_session() -> None:
    """
    Check the shipped foreign-memory limit is above a desktop's use.

    :returns: None; a pass means the limit is at least 1000 MiB, so a
        desktop session holding 300 to 700 MiB does not mark runs dirty.
    :rtype: None
    """
    experiment = load_experiment(SHIPPED)
    assert experiment.measurement.abort_if_foreign_gpu_mb_over >= 1000


MINIMAL = """\
name: tiny
model: qwen3-1.7b-q8_0
task: chat
seed: 1
factors:
  - {name: a, kind: numeric, flag: --x, low: 1, high: 3}
  - {name: b, kind: numeric, flag: --y, low: 1, high: 3}
  - {name: c, kind: numeric, flag: --z, low: 1, high: 3}
responses: [gen_tps]
objective: {maximize: gen_tps}
design: {type: full}
measurement: {case: long}
guard: {eval: ifeval}
"""


def test_every_optional_key_reaches_its_field(tmp_path: Path) -> None:
    """
    Check each optional key of the example sets its own field.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means design, measurement and guard hold the
        written values, and none holds a default.
    :rtype: None
    """
    experiment = load_experiment(write(tmp_path, EXAMPLE))
    design = experiment.design
    assert (design.center_points, design.replicates) == (1, 3)
    assert design.block == "replicate"
    measurement = experiment.measurement
    assert measurement.case == "long"
    assert measurement.max_tokens == 256
    assert measurement.requests == 2
    assert measurement.warmup_requests == 0
    assert measurement.sample_every_s == 0.5
    assert measurement.cooldown_gpu_temp_c == 50.0
    assert measurement.cooldown_timeout_s == 60.0
    assert measurement.abort_if_foreign_gpu_mb_over == 100
    assert measurement.block_minutes == 10
    assert experiment.guard.test == "sign"


def test_a_minimal_file_takes_the_domain_defaults(tmp_path: Path) -> None:
    """
    Check absent optional keys give the defaults of the domain types.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means each section equals its default value.
    :rtype: None
    """
    experiment = load_experiment(write(tmp_path, MINIMAL))
    assert experiment.design == Design(DesignType.FULL)
    assert experiment.measurement == Measurement(case="long")
    assert experiment.guard == Guard(suite="ifeval")
    assert experiment.objective.limits == ()


def test_guard_items_think_and_generators_are_read(tmp_path: Path) -> None:
    """
    Check the keys that the example leaves out reach their fields.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means items, think and the generators are the
        written ones.
    :rtype: None
    """
    text = MINIMAL.replace(
        "design: {type: full}",
        "design: {type: fraction, generators: [C=AB]}",
    ).replace(
        "guard: {eval: ifeval}",
        "guard: {eval: ifeval, items: 5, think: true}",
    )
    experiment = load_experiment(write(tmp_path, text))
    assert experiment.design.type is DesignType.FRACTION
    assert experiment.design.generators == ("C=AB",)
    assert experiment.guard.items == 5
    assert experiment.guard.think is True


def test_partial_measurement_keys_leave_the_rest_default(
    tmp_path: Path,
) -> None:
    """
    Check one key set does not move the others.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means only the named fields changed.
    :rtype: None
    """
    text = MINIMAL.replace(
        "measurement: {case: long}",
        "measurement: {case: long, sample_every_s: 2, block_minutes: 7,"
        " abort_if_foreign_gpu_mb_over: 9, cooldown: {gpu_temp_c: 44}}",
    )
    got = load_experiment(write(tmp_path, text)).measurement
    expected = Measurement(
        case="long",
        sample_every_s=2.0,
        block_minutes=7,
        abort_if_foreign_gpu_mb_over=9,
        cooldown_gpu_temp_c=44.0,
    )
    assert got == expected


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("seed: 1\n", "seed: true\n", "file.seed: must be a whole number"),
        ("seed: 1\n", "seed: 1.5\n", "file.seed: must be a whole number"),
        ("seed: 1\n", 'seed: "1"\n', "file.seed: must be a whole number"),
        ("name: tiny\n", "name: 5\n", "file.name: must be text"),
        (
            "low: 1, high: 3}\n  - {name: b",
            "low: true, high: 3}\n  - {name: b",
            "factors[0].low: must be a number",
        ),
        (
            "{case: long}",
            "{case: long, sample_every_s: true}",
            "sample_every_s",
        ),
        (
            "{case: long}",
            '{case: long, sample_every_s: "1"}',
            "must be a number",
        ),
        ("{case: long}", "{case: long, max_tokens: true}", "max_tokens"),
        (
            "{case: long}",
            "{case: long, cooldown: 3}",
            "measurement.cooldown: must be a mapping",
        ),
        ("design: {type: full}", "design: 3", "design: must be a mapping"),
        (
            "design: {type: full}",
            "design: {type: full, generators: x}",
            "design.generators: must be a list",
        ),
        (
            "responses: [gen_tps]",
            "responses: gen_tps",
            "responses: must be a list of names",
        ),
        (
            "responses: [gen_tps]",
            "responses: [1, 2]",
            "responses: must be a list of names",
        ),
        (
            "responses: [gen_tps]",
            "responses: [gen_tps, 2]",
            "responses: must be a list of names",
        ),
        (
            "objective: {maximize: gen_tps}",
            "objective: {}",
            "set exactly one of maximize and minimize",
        ),
    ],
)
def test_a_wrong_type_is_refused_with_its_place(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    """
    Check each wrong shape of a value is refused and says where.

    :param Path tmp_path: A temporary directory.
    :param str old: The text to replace in the minimal file.
    :param str new: The replacement that breaks it.
    :param str message: A part of the message.
    :returns: None; a pass means ConfigError holds the message.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=re.escape(message)):
        load_text(tmp_path, MINIMAL.replace(old, new))


@pytest.mark.parametrize(
    "bound", ["inf", "-inf", "nan", "Infinity", "1e999", "", "  "]
)
def test_a_limit_must_hold_a_finite_number(tmp_path: Path, bound: str) -> None:
    """
    Check infinite, not-a-number and empty bounds are refused.

    :param Path tmp_path: A temporary directory.
    :param str bound: The text after the comparator.
    :returns: None; a pass means ConfigError names the response and the
        expected form.
    :rtype: None
    """
    text = MINIMAL.replace(
        "{maximize: gen_tps}",
        f'{{maximize: gen_tps, limits: {{vram_used_mb: "<= {bound}"}}}}',
    ).replace("[gen_tps]", "[gen_tps, vram_used_mb]")
    with pytest.raises(ConfigError, match=r"vram_used_mb: expected '<="):
        load_text(tmp_path, text)


@pytest.mark.parametrize(
    ("text", "comparator", "bound"),
    [
        ("<= 7000", Comparator.LE, 7000.0),
        ("  <= 7000", Comparator.LE, 7000.0),
        ("<=  7000", Comparator.LE, 7000.0),
        ("<=7000 ", Comparator.LE, 7000.0),
        (">= -3.5", Comparator.GE, -3.5),
        (">=1e3", Comparator.GE, 1000.0),
    ],
)
def test_a_limit_allows_spaces_around_its_parts(
    tmp_path: Path, text: str, comparator: Comparator, bound: float
) -> None:
    """
    Check blanks around the comparator and the number are accepted.

    :param Path tmp_path: A temporary directory.
    :param str text: The limit text.
    :param Comparator comparator: The expected comparator.
    :param float bound: The expected bound.
    :returns: None; a pass means the limit holds both parts.
    :rtype: None
    """
    source = MINIMAL.replace(
        "{maximize: gen_tps}",
        f'{{maximize: gen_tps, limits: {{vram_used_mb: "{text}"}}}}',
    ).replace("[gen_tps]", "[gen_tps, vram_used_mb]")
    (limit,) = load_experiment(write(tmp_path, source)).objective.limits
    assert (limit.comparator, limit.bound) == (comparator, bound)


def test_a_limit_that_is_not_text_is_refused(tmp_path: Path) -> None:
    """
    Check a number where the limit text belongs is refused.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means ConfigError names the response.
    :rtype: None
    """
    source = MINIMAL.replace(
        "{maximize: gen_tps}",
        "{maximize: gen_tps, limits: {vram_used_mb: 7000}}",
    ).replace("[gen_tps]", "[gen_tps, vram_used_mb]")
    with pytest.raises(ConfigError, match=r"objective.limits.vram_used_mb"):
        load_text(tmp_path, source)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            "design: {type: full}",
            "design: {type: full, replicates: 0}",
            "exp.yaml: file.design: replicates must be at least 1",
        ),
        (
            "{case: long}",
            "{case: long, requests: 0}",
            "exp.yaml: file.measurement: requests must be at least 1",
        ),
        (
            "{eval: ifeval}",
            "{eval: ifeval, items: 0}",
            "exp.yaml: file.guard: items must be at least 1",
        ),
        (
            "low: 1, high: 3}\n  - {name: b",
            "low: 3, high: 3}\n  - {name: b",
            "exp.yaml: factors[0]: high must be above low",
        ),
    ],
)
def test_a_domain_error_is_prefixed_once_with_its_place(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    """
    Check a domain rule says which section broke it, once.

    :param Path tmp_path: A temporary directory.
    :param str old: The text to replace in the minimal file.
    :param str new: The replacement that breaks the rule.
    :param str message: The whole message after the path prefix.
    :returns: None; a pass means the message holds the place and rule
        and the place is not repeated.
    :rtype: None
    """
    with pytest.raises(ConfigError) as raised:
        load_text(tmp_path, MINIMAL.replace(old, new))
    text = str(raised.value)
    assert text.endswith(message)
    assert text.count(message.split(": ")[1] + ":") == 1


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            "{name: a, kind: numeric, ",
            "{name: a, ",
            "factors[0]: 'kind' is required",
        ),
        ("{type: full}", "{}", "design: 'type' is required"),
        ("{eval: ifeval}", "{}", "guard: 'eval' is required"),
        ("{case: long}", "{}", "measurement: 'case' is required"),
    ],
)
def test_a_missing_required_key_is_named(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    """
    Check each required key of a section is reported by name.

    :param Path tmp_path: A temporary directory.
    :param str old: The text to replace in the minimal file.
    :param str new: The replacement that drops the key.
    :param str message: The expected message part.
    :returns: None; a pass means ConfigError holds it.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=re.escape(message)):
        load_text(tmp_path, MINIMAL.replace(old, new))


def test_a_directory_and_a_binary_file_are_config_errors(
    tmp_path: Path,
) -> None:
    """
    Check a path that is a directory and a file that is not text fail.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means "cannot read" for the directory and
        "invalid YAML" for bytes that are not UTF-8.
    :rtype: None
    """
    with pytest.raises(ConfigError, match="cannot read"):
        load_experiment(tmp_path)
    binary = tmp_path / "bin.yaml"
    binary.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_experiment(binary)


def test_factors_and_levels_must_have_their_shape(tmp_path: Path) -> None:
    """
    Check `factors` must be a list and `levels` a mapping.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means ConfigError names each place.
    :rtype: None
    """
    head, _, tail = MINIMAL.partition("factors:\n")
    rest = tail.split("responses:", 1)[1]
    flat = f"{head}factors: 3\nresponses:{rest}"
    with pytest.raises(ConfigError, match=r"factors: must be a list"):
        load_text(tmp_path, flat)
    bent = MINIMAL.replace(
        "  - {name: c, kind: numeric, flag: --z, low: 1, high: 3}",
        "  - {name: c, kind: categorical, levels: [x]}",
    )
    with pytest.raises(ConfigError, match=r"factors\[2\].levels: must be a"):
        load_text(tmp_path, bent)


@pytest.mark.parametrize(
    ("missing", "message"),
    [("low", "low is required"), ("high", "high must be above low")],
)
def test_a_numeric_factor_needs_both_ends(
    tmp_path: Path, missing: str, message: str
) -> None:
    """
    Check a numeric factor without `low` or `high` is a readable error.

    :param Path tmp_path: A temporary directory.
    :param str missing: The end that is left out.
    :param str message: The expected refusal.
    :returns: None; a pass means ConfigError holds the refusal and does
        not leak a KeyError.
    :rtype: None
    """
    ends = {"low": "low: 1, ", "high": "high: 3"}
    text = MINIMAL.replace(
        "{name: a, kind: numeric, flag: --x, low: 1, high: 3}",
        "{name: a, kind: numeric, flag: --x, "
        + ", ".join(v.strip(", ") for k, v in ends.items() if k != missing)
        + "}",
    )
    with pytest.raises(ConfigError, match=message):
        load_text(tmp_path, text)


def test_list_messages_read_in_full(tmp_path: Path) -> None:
    """
    Check the two list refusals say exactly what is expected.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the whole texts after the path.
    :rtype: None
    """
    head, _, tail = MINIMAL.partition("factors:\n")
    rest = tail.split("responses:", 1)[1]
    with pytest.raises(ConfigError) as flat:
        load_text(tmp_path, f"{head}factors: 3\nresponses:{rest}")
    assert str(flat.value).endswith("exp.yaml: factors: must be a list")
    with pytest.raises(ConfigError) as names:
        load_text(tmp_path, MINIMAL.replace("[gen_tps]", "[1]"))
    assert str(names.value).endswith(
        "exp.yaml: responses: must be a list of names"
    )


def test_a_baseline_section_becomes_the_run_setting(tmp_path: Path) -> None:
    """
    Check `baseline` maps its flags and context to a `RunSetting`.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means both keys reached the setting.
    :rtype: None
    """
    text = MINIMAL + (
        "baseline: {flags: ['--cache-type-k q8_0', '-b 512'],"
        " context_length: 4096}\n"
    )
    baseline = load_experiment(write(tmp_path, text)).baseline
    assert baseline == RunSetting(("--cache-type-k q8_0", "-b 512"), 4096)


def test_a_baseline_may_hold_only_one_key(tmp_path: Path) -> None:
    """
    Check each key of `baseline` is optional.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a flags-only and a context-only baseline
        load with the other key at its default.
    :rtype: None
    """
    flags = load_experiment(
        write(tmp_path, MINIMAL + "baseline: {flags: ['-b 512']}\n")
    )
    context = load_experiment(
        write(tmp_path, MINIMAL + "baseline: {context_length: 2048}\n")
    )
    assert flags.baseline == RunSetting(("-b 512",), None)
    assert context.baseline == RunSetting((), 2048)


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ("{flagz: []}", "baseline: unknown key 'flagz'"),
        ("[1]", "baseline: must be a mapping"),
        ("{flags: '-b 512'}", "baseline.flags: must be a list of text"),
        ("{flags: [1]}", "baseline.flags: must be a list of text"),
        ("{flags: ['  ']}", "baseline: flags must not hold a blank line"),
        (
            "{context_length: 'big'}",
            "baseline.context_length: must be a whole",
        ),
        ("{context_length: 0}", "baseline: context_length must be at least 1"),
    ],
)
def test_a_bad_baseline_is_refused_with_its_place(
    tmp_path: Path, section: str, message: str
) -> None:
    """
    Check each invalid `baseline` is a `ConfigError` naming the place.

    :param Path tmp_path: A temporary directory.
    :param str section: The text of the `baseline` section.
    :param str message: The message that must appear.
    :returns: None; a pass means the error names the file and the place.
    :rtype: None
    """
    with pytest.raises(ConfigError, match=re.escape(message)) as error:
        load_text(tmp_path, f"{MINIMAL}baseline: {section}\n")
    assert "exp.yaml: " in str(error.value)


def test_a_missing_guard_section_is_named(tmp_path: Path) -> None:
    """
    Check an experiment without `guard` is refused by name.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means ConfigError says `guard` is required.
    :rtype: None
    """
    text = MINIMAL.replace("guard: {eval: ifeval}\n", "")
    with pytest.raises(ConfigError, match="'guard' is required"):
        load_text(tmp_path, text)


def test_an_unknown_baseline_key_is_refused_with_its_place(
    tmp_path: Path,
) -> None:
    """
    Check a misspelled `context_length` in `baseline` is not accepted.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means ConfigError names the key and section.
    :rtype: None
    """
    text = f"{MINIMAL}baseline: {{contex_length: 2048}}\n"
    with pytest.raises(ConfigError, match="baseline: unknown key"):
        load_text(tmp_path, text)
