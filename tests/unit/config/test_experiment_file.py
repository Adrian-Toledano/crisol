"""Tests for loading a tuning experiment file.

The file is ordered constants, functions, then tests.
"""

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
