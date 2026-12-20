"""Load a tuning experiment file into the domain `Experiment`.

The file layout is in the Phase 7 plan ("The experiment file"). The
module is ordered functions only; the top function comes first and its
helpers follow in the order it calls them.
"""

import hashlib
import math
from pathlib import Path
from typing import Any

import yaml

from crisol.config.settings import ConfigError
from crisol.domain.tuning import (
    Comparator,
    Design,
    DesignType,
    Experiment,
    Factor,
    FactorKind,
    Goal,
    Guard,
    Level,
    Limit,
    Measurement,
    Objective,
    Scale,
)
from crisol.domain.tuning_catalog import response_by_name


def load_experiment(path: Path) -> Experiment:
    """
    Read an experiment file.

    :param Path path: The YAML file.
    :returns: The validated experiment.
    :rtype: Experiment
    :raises ConfigError: If the file is missing or invalid.
    """
    raw = read_bytes(path)
    document = parse_document(path, raw)
    try:
        return build_experiment(document, raw)
    except (ValueError, KeyError, TypeError) as error:
        raise ConfigError(f"{path}: {error}") from error


def read_bytes(path: Path) -> bytes:
    """
    Read the file as bytes.

    :param Path path: The file.
    :returns: Its content.
    :rtype: bytes
    :raises ConfigError: If it cannot be read.
    """
    try:
        return path.read_bytes()
    except OSError as error:
        raise ConfigError(f"{path}: cannot read: {error}") from error


def parse_document(path: Path, raw: bytes) -> dict[str, Any]:
    """
    Parse the YAML into a mapping.

    :param Path path: The file, for messages.
    :param bytes raw: The file content.
    :returns: The top-level mapping.
    :rtype: dict[str, Any]
    :raises ConfigError: If it is not YAML or not a mapping.
    """
    try:
        document = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        raise ConfigError(f"{path}: invalid YAML: {error}") from error
    if not isinstance(document, dict):
        raise ConfigError(f"{path}: the file must be a mapping")
    return document


def build_experiment(document: dict[str, Any], raw: bytes) -> Experiment:
    """
    Build the experiment from the parsed mapping.

    :param dict[str, Any] document: The top-level mapping.
    :param bytes raw: The file bytes, for the hash.
    :returns: The experiment.
    :rtype: Experiment
    :raises ValueError: If a value is invalid.
    :raises KeyError: If a required key is missing.
    :raises TypeError: If a value has the wrong type.
    """
    responses = tuple(document["responses"])
    for name in responses:
        response_by_name(name)
    return Experiment(
        name=document["name"],
        model=document["model"],
        task=document["task"],
        seed=document["seed"],
        factors=tuple(build_factor(item) for item in document["factors"]),
        responses=responses,
        objective=build_objective(document["objective"]),
        design=build_design(document["design"]),
        measurement=build_measurement(document["measurement"]),
        guard=build_guard(document["guard"]),
        file_hash=hashlib.sha256(raw).hexdigest(),
    )


def build_factor(item: dict[str, Any]) -> Factor:
    """
    Build one factor.

    :param dict[str, Any] item: One entry of `factors`.
    :returns: The factor.
    :rtype: Factor
    """
    kind = FactorKind(item["kind"])
    if kind is FactorKind.CATEGORICAL:
        levels = tuple(
            Level(name, tuple(flags)) for name, flags in item["levels"].items()
        )
        return Factor(item["name"], kind, levels=levels)
    return Factor(
        item["name"],
        kind,
        low=item["low"],
        high=item["high"],
        scale=Scale(item.get("scale", "linear")),
        flag=item.get("flag"),
        key=item.get("key"),
        integer=item.get("integer", True),
    )


def build_objective(item: dict[str, Any]) -> Objective:
    """
    Build the objective from `maximize:` or `minimize:` and `limits:`.

    :param dict[str, Any] item: The `objective` mapping.
    :returns: The objective.
    :rtype: Objective
    """
    limits = tuple(
        parse_limit(response, text)
        for response, text in item.get("limits", {}).items()
    )
    if "maximize" in item:
        return Objective(item["maximize"], Goal.MAXIMIZE, limits)
    return Objective(item["minimize"], Goal.MINIMIZE, limits)


def parse_limit(response: str, text: Any) -> Limit:
    """
    Parse a limit text such as `"<= 7000"`.

    :param str response: The response the limit is on.
    :param Any text: The text: a comparator and a number.
    :returns: The limit.
    :rtype: Limit
    :raises ValueError: If the text is not a comparator and a number.
        The message names the response.
    """
    message = f"limit on {response}: expected '<= number' or '>= number'"
    if not isinstance(text, str):
        raise ValueError(message)
    for comparator in Comparator:
        if text.strip().startswith(comparator.value):
            start = len(comparator.value)
            number = text.strip()[start:]
            return Limit(response, comparator, parse_bound(number, message))
    raise ValueError(message)


def parse_bound(number: str, message: str) -> float:
    """
    Parse the number of a limit text.

    :param str number: The text after the comparator.
    :param str message: The error message to raise.
    :returns: The bound.
    :rtype: float
    :raises ValueError: With `message` if it is not a number.
    """
    try:
        bound = float(number)
    except ValueError:
        raise ValueError(message) from None
    if not math.isfinite(bound):
        raise ValueError(message)
    return bound


def build_design(item: dict[str, Any]) -> Design:
    """
    Build the design.

    :param dict[str, Any] item: The `design` mapping.
    :returns: The design.
    :rtype: Design
    """
    return Design(
        type=DesignType(item["type"]),
        center_points=item.get("center_points", 2),
        replicates=item.get("replicates", 2),
        block=item.get("block", "replicate"),
        generators=tuple(item.get("generators", ())),
    )


def build_measurement(item: dict[str, Any]) -> Measurement:
    """
    Build the measurement; `cooldown` maps to two fields.

    :param dict[str, Any] item: The `measurement` mapping.
    :returns: The measurement.
    :rtype: Measurement
    """
    fields = {key: value for key, value in item.items() if key != "cooldown"}
    cooldown = item.get("cooldown", {})
    if "gpu_temp_c" in cooldown:
        fields["cooldown_gpu_temp_c"] = cooldown["gpu_temp_c"]
    if "timeout_s" in cooldown:
        fields["cooldown_timeout_s"] = cooldown["timeout_s"]
    return Measurement(**fields)


def build_guard(item: dict[str, Any]) -> Guard:
    """
    Build the guard; `eval` is the suite.

    :param dict[str, Any] item: The `guard` mapping.
    :returns: The guard.
    :rtype: Guard
    """
    fields = {key: value for key, value in item.items() if key != "eval"}
    return Guard(suite=item["eval"], **fields)
