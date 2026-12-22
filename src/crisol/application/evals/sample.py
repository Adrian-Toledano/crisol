"""A fixed stratified sample of an eval suite.

The sample is a pure function of the items and a size: no random generator
runs, so it is the same on every call and every machine until the items
file changes. Items are grouped in strata, ordered inside a stratum by a
hash of their id, and taken one stratum after another in rounds, so each
stratum is present as soon as the size allows and none takes more than one
item above another.

The file is ordered constants, functions.
"""

import hashlib
import re
from collections.abc import Sequence

from crisol.domain.evals import EvalItem, EvalSuite

NUMBER_SUFFIX = re.compile(r"_\d+$")


def sample_items(items: Sequence[EvalItem], size: int) -> tuple[EvalItem, ...]:
    """
    Pick a fixed sample spread over the strata of the items.

    :param Sequence[EvalItem] items: The items of one suite, in any order.
    :param int size: How many to pick; a size above the number of items
        returns all of them.
    :returns: The picked items, sorted by id, no item twice.
    :rtype: tuple[EvalItem, ...]
    """
    queues = [
        sorted(group, key=lambda item: digest(item.item_id))
        for group in group_by_stratum(items)
    ]
    queues.sort(key=lambda queue: digest(stratum_of(queue[0])))
    chosen: list[EvalItem] = []
    depth = 0
    while len(chosen) < min(size, len(items)):
        for queue in queues:
            if depth < len(queue) and len(chosen) < size:
                chosen.append(queue[depth])
        depth += 1
    return tuple(sorted(chosen, key=lambda item: item.item_id))


def group_by_stratum(items: Sequence[EvalItem]) -> list[list[EvalItem]]:
    """
    Split the items by stratum.

    :param Sequence[EvalItem] items: The items.
    :returns: One list per stratum.
    :rtype: list[list[EvalItem]]
    """
    groups: dict[str, list[EvalItem]] = {}
    for item in items:
        groups.setdefault(stratum_of(item), []).append(item)
    return list(groups.values())


def stratum_of(item: EvalItem) -> str:
    """
    Name the stratum of an item.

    IFEval: the first instruction id. BFCL: the category in the id, the
    id without its trailing number (the function names are almost all
    different, so they cannot make strata). GSM8K: one stratum.

    :param EvalItem item: The item.
    :returns: The stratum name.
    :rtype: str
    """
    if item.suite == EvalSuite.IFEVAL:
        return item.instructions[0].instruction_id
    if item.suite == EvalSuite.BFCL:
        return NUMBER_SUFFIX.sub("", item.item_id)
    return ""


def digest(text: str) -> str:
    """
    Hash a text, to order things without a random generator.

    :param str text: The text.
    :returns: The hexadecimal SHA-256 of the text.
    :rtype: str
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
