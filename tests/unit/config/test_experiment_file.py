"""Tests for loading a tuning experiment file.

The file is ordered constants, functions, then tests.
"""

import hashlib
import re
from pathlib import Path

import pytest

from crisol.config.experiment_file import load_experiment
from crisol.config.settings import ConfigError
from crisol.domain.tuning import (
    Comparator,
    DesignType,
    FactorKind,
    Goal,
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
