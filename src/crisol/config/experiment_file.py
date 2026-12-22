"""Load a tuning experiment file into the domain `Experiment`.

The file layout is in the Phase 7 plan ("The experiment file"). The
module is ordered constants, the `Section` class, then functions; the
top function comes first and its helpers follow in the order it calls
them.
"""

import hashlib
import math
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

from crisol.domain.errors import ConfigError
from crisol.domain.evals import EVAL_SUITES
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
    RunSetting,
    Scale,
)
from crisol.domain.tuning_catalog import response_by_name
from crisol.yaml_file import parse_yaml_bytes

TOP_KEYS = (
    "name",
    "model",
    "task",
    "seed",
    "factors",
    "responses",
    "objective",
    "design",
    "measurement",
    "guard",
    "baseline",
)
OPTIONAL_TOP_KEYS = ("baseline",)
TOP_REQUIRED = tuple(key for key in TOP_KEYS if key not in OPTIONAL_TOP_KEYS)
FACTOR_KEYS = (
    "name",
    "kind",
    "low",
    "high",
    "scale",
    "flag",
    "key",
    "levels",
)
OBJECTIVE_KEYS = ("maximize", "minimize", "limits")
DESIGN_KEYS = ("type", "center_points", "replicates", "block", "generators")
MEASUREMENT_KEYS = (
    "case",
    "max_tokens",
    "requests",
    "warmup_requests",
    "sample_every_s",
    "cooldown",
    "abort_if_foreign_gpu_mb_over",
    "block_minutes",
)
COOLDOWN_KEYS = ("gpu_temp_c", "timeout_s")
GUARD_FILE_KEYS = ("eval", "test", "items", "think")
BASELINE_KEYS = ("flags", "context_length")


class Section:
    """
    A mapping of the file with the name of its place, for messages.

    :ivar str where: The place, such as `design` or `factors[1]`.
    :ivar dict[str, Any] items: The mapping.
    """

    def __init__(self, where: str, items: Any) -> None:
        """
        Wrap a mapping.

        :param str where: The place in the file.
        :param Any items: The value found there.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the value is not a mapping.
        """
        if not isinstance(items, dict):
            raise ValueError(f"{where}: must be a mapping")
        self.where = where
        self.items: dict[str, Any] = items

    def allow(
        self, keys: tuple[str, ...], required: tuple[str, ...] = ()
    ) -> None:
        """
        Refuse unknown keys and require some.

        :param tuple[str, ...] keys: Every key that may appear.
        :param tuple[str, ...] required: The keys that must appear.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a key is unknown or a required one is
            missing; the message names it.
        """
        for key in self.items:
            if key not in keys:
                raise ValueError(f"{self.where}: unknown key '{key}'")
        for key in required:
            if key not in self.items:
                raise ValueError(f"{self.where}: '{key}' is required")

    def child(self, key: str) -> "Section":
        """
        Take a nested mapping.

        :param str key: The key.
        :returns: The section for it; an absent key is an empty one.
        :rtype: Section
        :raises ValueError: If the value is not a mapping.
        """
        return Section(f"{self.where}.{key}", self.items.get(key, {}))

    def text(self, key: str) -> str:
        """
        Take a text value.

        :param str key: The key.
        :returns: The text.
        :rtype: str
        :raises ValueError: If it is not text.
        """
        value = self.items[key]
        if not isinstance(value, str):
            raise ValueError(f"{self.where}.{key}: must be text")
        return value

    def integer(self, key: str) -> int:
        """
        Take a whole number.

        :param str key: The key.
        :returns: The number.
        :rtype: int
        :raises ValueError: If it is not an integer.
        """
        value = self.items[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{self.where}.{key}: must be a whole number")
        return value

    def number(self, key: str) -> float:
        """
        Take a number.

        :param str key: The key.
        :returns: The number.
        :rtype: float
        :raises ValueError: If it is not a number.
        """
        value = self.items[key]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{self.where}.{key}: must be a number")
        return float(value)

    def choice[E: StrEnum](self, key: str, kind: type[E]) -> E:
        """
        Take a value of an enumeration.

        :param str key: The key.
        :param type[E] kind: The enumeration.
        :returns: The member.
        :rtype: E
        :raises ValueError: If the value is not one of the members.
        """
        try:
            return kind(self.items[key])
        except ValueError:
            names = tuple(member.value for member in kind)
            raise ValueError(
                f"{self.where}.{key}: must be one of {names}"
            ) from None

    def build[**P, T](
        self, factory: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """
        Run a domain constructor and name this place on failure.

        :param Callable[P, T] factory: Builds a domain value.
        :param args: The positional arguments of the factory.
        :param kwargs: The keyword arguments of the factory.
        :returns: What the factory returns.
        :rtype: T
        :raises ValueError: With the place in front of the message.
        """
        try:
            return factory(*args, **kwargs)
        except ValueError as error:
            if str(error).startswith(self.where):
                raise
            raise ValueError(f"{self.where}: {error}") from error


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
    except ValueError as error:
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
    document = parse_yaml_bytes(path, raw, ConfigError)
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
    :raises ValueError: If a key is unknown or missing or a value is
        invalid. The message names the field.
    """
    top = Section("file", document)
    top.allow(TOP_KEYS, required=TOP_REQUIRED)
    responses = build_responses(top)
    experiment = Experiment(
        name=top.text("name"),
        model=top.text("model"),
        task=top.text("task"),
        seed=top.integer("seed"),
        factors=build_factors(top),
        responses=responses,
        objective=build_objective(top.child("objective")),
        design=build_design(top.child("design")),
        measurement=build_measurement(top.child("measurement")),
        guard=build_guard(top.child("guard")),
        file_hash=hashlib.sha256(raw).hexdigest(),
        baseline=build_baseline(top),
    )
    return experiment


def build_responses(top: Section) -> tuple[str, ...]:
    """
    Read the response names and check them against the catalog.

    :param Section top: The top-level section.
    :returns: The names.
    :rtype: tuple[str, ...]
    :raises ValueError: If the list is invalid or a name is unknown.
    """
    names = top.items["responses"]
    if not isinstance(names, list) or not all(
        isinstance(name, str) for name in names
    ):
        raise ValueError("responses: must be a list of names")
    for name in names:
        top.build(response_by_name, name)
    return tuple(names)


def build_factors(top: Section) -> tuple[Factor, ...]:
    """
    Build the factor list.

    :param Section top: The top-level section.
    :returns: The factors in file order.
    :rtype: tuple[Factor, ...]
    :raises ValueError: If `factors` is not a list or a factor is
        invalid.
    """
    items = top.items["factors"]
    if not isinstance(items, list):
        raise ValueError("factors: must be a list")
    return tuple(
        build_factor(Section(f"factors[{index}]", item))
        for index, item in enumerate(items)
    )


def build_factor(item: Section) -> Factor:
    """
    Build one factor.

    :param Section item: One entry of `factors`.
    :returns: The factor.
    :rtype: Factor
    :raises ValueError: If a key is unknown or a value is invalid.
    """
    item.allow(FACTOR_KEYS, required=("name", "kind"))
    kind = item.choice("kind", FactorKind)
    if kind is FactorKind.CATEGORICAL:
        return build_categorical(item)
    return build_numeric(item)


def build_categorical(item: Section) -> Factor:
    """
    Build a categorical factor; `levels` maps a name to flag lines.

    :param Section item: The factor entry.
    :returns: The factor.
    :rtype: Factor
    :raises ValueError: If `levels` is not a mapping of flag lists.
    """
    levels = item.items.get("levels")
    if not isinstance(levels, dict):
        raise ValueError(f"{item.where}.levels: must be a mapping")
    built = tuple(
        item.build(Level, str(name), tuple(flags))
        for name, flags in levels.items()
    )
    return item.build(
        lambda: Factor(item.text("name"), FactorKind.CATEGORICAL, levels=built)
    )


def build_numeric(item: Section) -> Factor:
    """
    Build a numeric factor.

    :param Section item: The factor entry.
    :returns: The factor.
    :rtype: Factor
    :raises ValueError: If a value is missing or invalid.
    """
    flag = item.text("flag") if "flag" in item.items else None
    key = item.text("key") if "key" in item.items else None
    scale = item.choice("scale", Scale) if "scale" in item.items else None
    return item.build(
        Factor,
        item.text("name"),
        FactorKind.NUMERIC,
        low=item.number("low") if "low" in item.items else None,
        high=item.number("high") if "high" in item.items else None,
        scale=scale or Scale.LINEAR,
        flag=flag,
        key=key,
    )


def build_objective(item: Section) -> Objective:
    """
    Build the objective from `maximize:` or `minimize:` and `limits:`.

    :param Section item: The `objective` section.
    :returns: The objective.
    :rtype: Objective
    :raises ValueError: If not exactly one of `maximize` and `minimize`
        is given or a limit is invalid.
    """
    item.allow(OBJECTIVE_KEYS)
    goals = [goal for goal in Goal if goal.value in item.items]
    if len(goals) != 1:
        raise ValueError(
            f"{item.where}: set exactly one of maximize and minimize"
        )
    limits = item.child("limits")
    parsed = tuple(
        parse_limit(f"{limits.where}.{response}", response, text)
        for response, text in limits.items.items()
    )
    response = item.text(goals[0].value)
    return item.build(Objective, response, goals[0], parsed)


def parse_limit(where: str, response: str, text: Any) -> Limit:
    """
    Parse a limit text such as `"<= 7000"`.

    :param str where: The place of the limit, for the message.
    :param str response: The response the limit is on.
    :param Any text: The text: a comparator and a number.
    :returns: The limit.
    :rtype: Limit
    :raises ValueError: If the text is not a comparator and a number.
        The message names the response.
    """
    message = f"{where}: expected '<= number' or '>= number'"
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
    :raises ValueError: With `message` if it is not a finite number.
    """
    try:
        bound = float(number)
    except ValueError:
        raise ValueError(message) from None
    if not math.isfinite(bound):
        raise ValueError(message)
    return bound


def build_design(item: Section) -> Design:
    """
    Build the design.

    :param Section item: The `design` section.
    :returns: The design.
    :rtype: Design
    :raises ValueError: If a key is unknown or a value is invalid.
    """
    item.allow(DESIGN_KEYS, required=("type",))
    defaults = Design(DesignType.FULL)
    generators = item.items.get("generators", [])
    if not isinstance(generators, list):
        raise ValueError(f"{item.where}.generators: must be a list")
    return item.build(
        Design,
        type=item.choice("type", DesignType),
        center_points=read_int(item, "center_points", defaults),
        replicates=read_int(item, "replicates", defaults),
        block=read_text(item, "block", defaults),
        generators=tuple(str(word) for word in generators),
    )


def build_measurement(item: Section) -> Measurement:
    """
    Build the measurement; `cooldown` maps to two fields.

    :param Section item: The `measurement` section.
    :returns: The measurement.
    :rtype: Measurement
    :raises ValueError: If a key is unknown or a value is invalid.
    """
    item.allow(MEASUREMENT_KEYS, required=("case",))
    cooldown = item.child("cooldown")
    cooldown.allow(COOLDOWN_KEYS)
    base = Measurement(case="x")
    return item.build(
        Measurement,
        case=item.text("case"),
        max_tokens=read_int(item, "max_tokens", base),
        requests=read_int(item, "requests", base),
        warmup_requests=read_int(item, "warmup_requests", base),
        sample_every_s=read_float(item, "sample_every_s", base),
        cooldown_gpu_temp_c=read_float(
            cooldown, "gpu_temp_c", base, "cooldown_gpu_temp_c"
        ),
        cooldown_timeout_s=read_float(
            cooldown, "timeout_s", base, "cooldown_timeout_s"
        ),
        abort_if_foreign_gpu_mb_over=read_int(
            item, "abort_if_foreign_gpu_mb_over", base
        ),
        block_minutes=read_int(item, "block_minutes", base),
    )


def build_guard(item: Section) -> Guard:
    """
    Build the guard; `eval` is the suite.

    :param Section item: The `guard` section.
    :returns: The guard.
    :rtype: Guard
    :raises ValueError: If a key is unknown or a value is invalid.
    """
    item.allow(GUARD_FILE_KEYS, required=("eval",))
    defaults = Guard(suite=EVAL_SUITES[0])
    return item.build(
        Guard,
        suite=item.text("eval"),
        test=read_text(item, "test", defaults),
        items=read_int(item, "items", defaults),
        think=bool(item.items.get("think", defaults.think)),
    )


def build_baseline(top: Section) -> RunSetting | None:
    """
    Build the optional baseline setting.

    :param Section top: The top-level section.
    :returns: The setting, or None when the file has no `baseline`.
    :rtype: RunSetting | None
    :raises ValueError: If a key is unknown or a value is invalid.
    """
    if "baseline" not in top.items:
        return None
    item = top.child("baseline")
    item.allow(BASELINE_KEYS)
    flags = item.items.get("flags", [])
    if not isinstance(flags, list) or not all(
        isinstance(line, str) for line in flags
    ):
        raise ValueError(f"{item.where}.flags: must be a list of text")
    context = (
        item.integer("context_length")
        if ("context_length" in item.items)
        else None
    )
    return item.build(RunSetting, tuple(flags), context)


def read_int(item: Section, key: str, defaults: Any, field: str = "") -> int:
    """
    Read a whole number, or the default of the domain type.

    :param Section item: The section.
    :param str key: The file key.
    :param Any defaults: A domain value that holds the defaults.
    :param str field: The attribute of `defaults` when it differs.
    :returns: The number.
    :rtype: int
    :raises ValueError: If it is not a whole number.
    """
    if key in item.items:
        return item.integer(key)
    return int(getattr(defaults, field or key))


def read_float(
    item: Section, key: str, defaults: Any, field: str = ""
) -> float:
    """
    Read a number, or the default of the domain type.

    :param Section item: The section.
    :param str key: The file key.
    :param Any defaults: A domain value that holds the defaults.
    :param str field: The attribute of `defaults` when it differs.
    :returns: The number.
    :rtype: float
    :raises ValueError: If it is not a number.
    """
    if key in item.items:
        return item.number(key)
    return float(getattr(defaults, field or key))


def read_text(item: Section, key: str, defaults: Any) -> str:
    """
    Read a text, or the default of the domain type.

    :param Section item: The section.
    :param str key: The file key.
    :param Any defaults: A domain value that holds the defaults.
    :returns: The text.
    :rtype: str
    :raises ValueError: If it is not text.
    """
    if key in item.items:
        return item.text(key)
    return str(getattr(defaults, key))
