"""Tests for the fixed stratified sample of an eval suite."""

from pathlib import Path

from crisol.application.evals.sample import sample_items, stratum_of
from crisol.application.evals.suites import QUICK_SIZES, SUITE_SOURCES
from crisol.domain.evals import (
    EvalItem,
    EvalSuite,
    ExpectedCall,
    ExpectedInstruction,
)

BENCH = Path(__file__).parents[4] / "config" / "bench"
TOOL = '{"type": "function", "function": {"name": "f"}}'


def ifeval_item(number: int, instruction: str) -> EvalItem:
    """
    Build an IFEval item whose first instruction is the given one.

    :param int number: Numbers the id.
    :param str instruction: The first instruction id.
    :returns: The item.
    :rtype: EvalItem
    """
    return EvalItem(
        f"ifeval-{number:03d}",
        EvalSuite.IFEVAL,
        "p",
        instructions=(ExpectedInstruction(instruction),),
    )


def gsm8k_item(number: int) -> EvalItem:
    """
    Build a GSM8K item.

    :param int number: Numbers the id.
    :returns: The item.
    :rtype: EvalItem
    """
    return EvalItem(
        f"gsm8k-{number:03d}", EvalSuite.GSM8K, "p", final_number=number
    )


def bfcl_item(item_id: str) -> EvalItem:
    """
    Build a BFCL item with the given id.

    :param str item_id: The id, such as `simple_python_3`.
    :returns: The item.
    :rtype: EvalItem
    """
    return EvalItem(
        item_id,
        EvalSuite.BFCL,
        "p",
        calls=(ExpectedCall("f"),),
        tools=(TOOL,),
    )


def ifeval_items() -> tuple[EvalItem, ...]:
    """
    Build 40 IFEval items over four instruction ids.

    :returns: The items.
    :rtype: tuple[EvalItem, ...]
    """
    kinds = ("a:one", "b:two", "c:three", "d:four")
    return tuple(ifeval_item(n, kinds[n % 4]) for n in range(40))


def test_the_same_items_come_back_on_every_call() -> None:
    """
    Specify that the sample is fixed, whatever the input order.

    :returns: None when two calls, one on a reversed input, agree.
    :rtype: None
    """
    items = ifeval_items()
    first = sample_items(items, 10)
    assert sample_items(items, 10) == first
    assert sample_items(tuple(reversed(items)), 10) == first


def test_the_sample_is_sorted_by_id_with_no_item_twice() -> None:
    """
    Specify the order and the uniqueness of the sample.

    :returns: None when ids are strictly increasing and the size is met.
    :rtype: None
    """
    ids = [i.item_id for i in sample_items(ifeval_items(), 13)]
    assert ids == sorted(set(ids))
    assert len(ids) == 13


def test_every_stratum_is_present_when_the_size_allows() -> None:
    """
    Specify that a sample as large as the strata count has each stratum.

    :returns: None when all four instruction ids appear in a sample of 4
        and in a sample of 6.
    :rtype: None
    """
    for size in (4, 6):
        chosen = sample_items(ifeval_items(), size)
        assert len({stratum_of(i) for i in chosen}) == 4


def test_strata_stay_balanced_beyond_one_per_stratum() -> None:
    """
    Specify that no stratum takes more than one item above another.

    :returns: None when a sample of 10 over 4 strata has 2 or 3 each.
    :rtype: None
    """
    chosen = sample_items(ifeval_items(), 10)
    counts = [
        sum(1 for i in chosen if stratum_of(i) == kind)
        for kind in {stratum_of(i) for i in chosen}
    ]
    assert sorted(counts) == [2, 2, 3, 3]


def test_a_size_above_the_total_returns_every_item_sorted() -> None:
    """
    Specify that a size larger than the suite returns the whole suite.

    :returns: None when all items come back, ordered by id.
    :rtype: None
    """
    items = tuple(reversed(ifeval_items()))
    assert sample_items(items, 500) == tuple(
        sorted(items, key=lambda i: i.item_id)
    )


def test_a_suite_without_strata_is_sampled_by_hash_order() -> None:
    """
    Specify that GSM8K items form one stratum and are still picked fixed.

    :returns: None when the sample has the size, differs from the first
        items, and is the same on a second call.
    :rtype: None
    """
    items = tuple(gsm8k_item(n) for n in range(50))
    chosen = sample_items(items, 10)
    assert len(chosen) == 10
    assert chosen != items[:10]
    assert sample_items(items, 10) == chosen


def test_the_bfcl_stratum_is_the_id_without_its_number() -> None:
    """
    Specify the BFCL stratum: the category in the id.

    :returns: None when numbered ids of one category share a stratum.
    :rtype: None
    """
    assert stratum_of(bfcl_item("simple_python_12")) == "simple_python"
    assert stratum_of(bfcl_item("multiple_3")) == "multiple"


def test_the_ifeval_stratum_is_the_first_instruction() -> None:
    """
    Specify the IFEval stratum.

    :returns: None when it is the id of the first instruction.
    :rtype: None
    """
    assert stratum_of(ifeval_item(1, "x:y")) == "x:y"


def test_the_shipped_suites_give_their_quick_sizes() -> None:
    """
    Specify the sample sizes 30, 30 and 20 on the shipped items.

    :returns: None when each sample has the size of its suite entry.
    :rtype: None
    """
    for name, source in SUITE_SOURCES.items():
        path = BENCH / source.folder / source.filename
        chosen = sample_items(source.load(path), QUICK_SIZES[name])
        assert len(chosen) == QUICK_SIZES[name]
    assert QUICK_SIZES == {"ifeval": 30, "gsm8k": 30, "bfcl": 20}


def test_a_full_sample_of_uneven_strata_takes_every_item_once() -> None:
    """
    Specify that rounds go deeper stratum by stratum and a short stratum
    stops giving items once it is empty.

    :returns: None when a sample as large as the items, over strata of 3
        and 1 items, holds every item exactly once.
    :rtype: None
    """
    items = (
        ifeval_item(1, "a:one"),
        ifeval_item(2, "a:one"),
        ifeval_item(3, "a:one"),
        ifeval_item(4, "b:two"),
    )
    chosen = sample_items(items, 4)
    assert [i.item_id for i in chosen] == [i.item_id for i in items]


def test_a_sample_larger_than_the_strata_ends_on_short_strata() -> None:
    """
    Specify that a stratum shorter than the round is skipped without error.

    :returns: None when a sample of 5 over strata of 3 and 2 items returns
        all five.
    :rtype: None
    """
    items = (
        ifeval_item(1, "a:one"),
        ifeval_item(2, "a:one"),
        ifeval_item(3, "a:one"),
        ifeval_item(4, "b:two"),
        ifeval_item(5, "b:two"),
    )
    assert len(sample_items(items, 99)) == 5


def test_a_gsm8k_item_has_the_single_empty_stratum() -> None:
    """
    Specify that GSM8K has one stratum, named by the empty string.

    :returns: None when the stratum name is empty.
    :rtype: None
    """
    assert stratum_of(gsm8k_item(1)) == ""
