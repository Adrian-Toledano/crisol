"""Read the eval items of the chosen suites (`crisol bench eval`).

The item files sit beside the bench prompts file, in one folder per suite.
`bench eval` reads each file once, whole, then cuts it to `--limit` items
or to the fixed `--quick` sample; `model route --eval` reads them to show
how the routing rules would split them.

The file holds only functions: the loader, the cut and the readers.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

from crisol.application.evals.sample import sample_items
from crisol.application.evals.suites import (
    QUICK_SIZES,
    SUITE_SOURCES,
    SuiteSource,
)
from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError
from crisol.domain.evals import EvalItem
from crisol.entrypoints.cli.common import SuiteChoice


def load_items(
    settings: Settings,
    suites: Sequence[SuiteChoice],
    limit: int | None,
) -> tuple[EvalItem, ...]:
    """
    Read the items of the chosen suites, cut to `limit` each.

    The item files sit beside the bench prompts file, in one folder per
    suite.

    :param Settings settings: Supplies `bench_prompts`.
    :param Sequence[SuiteChoice] suites: The suites, in run order.
    :param int | None limit: Items per suite, or None for all.
    :returns: The items of each suite in file order, suite after suite.
    :rtype: tuple[EvalItem, ...]
    :raises ConfigError: If an items file is invalid.
    :raises OSError: If an items file cannot be read.
    """
    whole = read_suites(settings, suites)
    return pick_items(whole, limit, False)


def read_suites(
    settings: Settings, suites: Sequence[SuiteChoice]
) -> dict[SuiteChoice, tuple[EvalItem, ...]]:
    """
    Read each items file once, whole.

    :param Settings settings: Supplies `bench_prompts`.
    :param Sequence[SuiteChoice] suites: The suites, in run order.
    :returns: Every item of each suite, in file order, by suite.
    :rtype: dict[SuiteChoice, tuple[EvalItem, ...]]
    :raises ConfigError: If an items file is invalid.
    :raises OSError: If an items file cannot be read.
    """
    root = settings.bench_prompts.parent
    whole: dict[SuiteChoice, tuple[EvalItem, ...]] = {}
    for suite in suites:
        source = SUITE_SOURCES[suite]
        path = root / source.folder / source.filename
        whole[suite] = read_suite(source, path)
    return whole


def pick_items(
    whole: Mapping[SuiteChoice, tuple[EvalItem, ...]],
    limit: int | None,
    quick: bool,
) -> tuple[EvalItem, ...]:
    """
    Cut each suite to `limit` items, or to its fixed sample when quick.

    :param Mapping[SuiteChoice, tuple[EvalItem, ...]] whole: Every item of
        each suite.
    :param int | None limit: Items per suite, or None for all.
    :param bool quick: Take the fixed sample of each suite instead.
    :returns: The items of each suite in file order (the sample, sorted by
        id, when quick), suite after suite.
    :rtype: tuple[EvalItem, ...]
    """
    items: list[EvalItem] = []
    for suite, found in whole.items():
        if quick:
            items.extend(sample_items(found, QUICK_SIZES[suite]))
        else:
            items.extend(found[:limit])
    return tuple(items)


def suite_totals(
    whole: Mapping[SuiteChoice, tuple[EvalItem, ...]],
) -> dict[str, int]:
    """
    Count the items of each whole suite, whatever the run takes of it.

    :param Mapping[SuiteChoice, tuple[EvalItem, ...]] whole: Every item of
        each suite.
    :returns: The item count by suite name.
    :rtype: dict[str, int]
    """
    return {suite.value: len(found) for suite, found in whole.items()}


def read_suite(source: SuiteSource, path: Path) -> tuple[EvalItem, ...]:
    """
    Read one items file, turning a bad file into a configuration error.

    :param SuiteSource source: How to read the suite.
    :param Path path: The items file.
    :returns: The items.
    :rtype: tuple[EvalItem, ...]
    :raises ConfigError: If the file holds an invalid item.
    :raises OSError: If the file cannot be read.
    """
    try:
        return source.load(path)
    except (ValueError, KeyError) as error:
        raise ConfigError(f"{path}: {error}") from error
