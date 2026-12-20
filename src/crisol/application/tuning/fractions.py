"""Two-level half-fraction designs with resolution and alias labels.

A fraction keeps a few base factors at full factorial and builds the other
factors as products of base columns (a generator such as `D=ABC`). The
price is aliasing: some effects cannot be told apart. Factors are lettered
A, B, C, ... in file order.
"""

from dataclasses import dataclass
from itertools import combinations, product

from crisol.domain.tuning_runs import AliasGroup

STANDARD_GENERATORS: dict[int, tuple[str, ...]] = {
    3: ("C=AB",),
    4: ("D=ABC",),
    5: ("E=ABCD",),
    6: ("E=ABC", "F=BCD"),
    7: ("D=AB", "E=AC", "F=BC", "G=ABC"),
}
LOW = -1.0
HIGH = 1.0
Word = frozenset[int]


@dataclass(frozen=True, slots=True)
class Generator:
    """
    One generated factor as a product of base factors.

    :ivar int target: The index of the generated factor.
    :ivar tuple[int, ...] sources: The indexes of the base factors it is
        the product of.
    """

    target: int
    sources: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Fraction:
    """
    A fraction of the full box.

    :ivar tuple[tuple[float, ...], ...] rows: The runs in standard order
        of the base factors; one coded value per factor.
    :ivar int resolution: The length of the shortest defining word.
    :ivar tuple[AliasGroup, ...] aliases: One entry per main effect and
        two-factor effect.
    """

    rows: tuple[tuple[float, ...], ...]
    resolution: int
    aliases: tuple[AliasGroup, ...]


def build_fraction(
    factor_count: int, generators: tuple[str, ...] = ()
) -> Fraction:
    """
    Build a fraction of the 2^k box.

    :param int factor_count: How many factors.
    :param tuple[str, ...] generators: Generator words such as `"D=ABC"`;
        empty picks the standard fraction for the count.
    :returns: The rows, the resolution and the aliases.
    :rtype: Fraction
    :raises ValueError: If there is no standard fraction for the count or
        a generator is malformed or inconsistent.
    """
    words = generators or standard_generators(factor_count)
    parsed = parse_generators(words, factor_count)
    rows = fraction_rows(factor_count, parsed)
    defining = defining_words(parsed)
    return Fraction(
        rows=rows,
        resolution=min(len(word) for word in defining),
        aliases=alias_groups(factor_count, defining),
    )


def corner_rows(factor_count: int) -> tuple[tuple[float, ...], ...]:
    """
    List every corner of a box in standard (Yates) order.

    :param int factor_count: How many factors, 1 or more.
    :returns: The 2^k rows; the first factor changes fastest.
    :rtype: tuple[tuple[float, ...], ...]
    """
    levels = (LOW, HIGH)
    reversed_rows = product(levels, repeat=factor_count)
    return tuple(tuple(reversed(row)) for row in reversed_rows)


def standard_generators(factor_count: int) -> tuple[str, ...]:
    """
    Look up the standard generators for a factor count.

    :param int factor_count: How many factors.
    :returns: The generator words.
    :rtype: tuple[str, ...]
    :raises ValueError: If the table has no entry.
    """
    if factor_count not in STANDARD_GENERATORS:
        raise ValueError(
            f"no standard fraction for {factor_count} factors; "
            "list the generators in the design"
        )
    return STANDARD_GENERATORS[factor_count]


def parse_generators(
    words: tuple[str, ...], factor_count: int
) -> tuple[Generator, ...]:
    """
    Read and check the generator words.

    :param tuple[str, ...] words: Words such as `"D=ABC"`.
    :param int factor_count: How many factors.
    :returns: The generators in the given order.
    :rtype: tuple[Generator, ...]
    :raises ValueError: If a word is malformed, names an unknown factor,
        repeats a target or uses a generated factor as a source.
    """
    parsed = tuple(parse_word(word, factor_count) for word in words)
    targets = [generator.target for generator in parsed]
    if len(set(targets)) != len(targets):
        raise ValueError("a generator target is used twice")
    for generator in parsed:
        if set(generator.sources) & set(targets):
            raise ValueError("a source must be a base factor, not generated")
    if len(parsed) >= factor_count:
        raise ValueError("a fraction needs at least one base factor")
    return parsed


def parse_word(word: str, factor_count: int) -> Generator:
    """
    Read one generator word.

    :param str word: Text such as `"D=ABC"`.
    :param int factor_count: How many factors.
    :returns: The generator.
    :rtype: Generator
    :raises ValueError: If the form is wrong, a letter is unknown or the
        target is among its own sources.
    """
    target, separator, sources = word.partition("=")
    if not separator or len(target) != 1 or not sources:
        raise ValueError(f"generator must have the form D=ABC: {word!r}")
    letters = (target, *sources)
    for letter in letters:
        if letter_index(letter) >= factor_count:
            raise ValueError(f"unknown factor letter {letter!r} in {word!r}")
    if target in sources:
        raise ValueError(f"a factor cannot be generated by itself: {word!r}")
    indexes = sorted({letter_index(c) for c in sources})
    return Generator(letter_index(target), tuple(indexes))


def letter_index(letter: str) -> int:
    """
    Turn a factor letter into its position.

    :param str letter: A letter; `A` is the first factor.
    :returns: The index; large for anything that is not a capital letter.
    :rtype: int
    """
    if len(letter) == 1 and "A" <= letter <= "Z":
        return ord(letter) - ord("A")
    return 10**6


def fraction_rows(
    factor_count: int, generators: tuple[Generator, ...]
) -> tuple[tuple[float, ...], ...]:
    """
    Build the runs: the base box plus the generated columns.

    :param int factor_count: How many factors.
    :param tuple[Generator, ...] generators: The generators.
    :returns: The coded rows, one value per factor.
    :rtype: tuple[tuple[float, ...], ...]
    """
    targets = {generator.target: generator for generator in generators}
    base = [i for i in range(factor_count) if i not in targets]
    return tuple(
        fill_row(factor_count, base, targets, base_row)
        for base_row in corner_rows(len(base))
    )


def fill_row(
    factor_count: int,
    base: list[int],
    targets: dict[int, Generator],
    base_row: tuple[float, ...],
) -> tuple[float, ...]:
    """
    Place the base values and compute the generated ones.

    :param int factor_count: How many factors.
    :param list[int] base: The base factor indexes.
    :param dict[int, Generator] targets: Generators by target index.
    :param tuple[float, ...] base_row: One value per base factor.
    :returns: The full row.
    :rtype: tuple[float, ...]
    """
    values = dict(zip(base, base_row, strict=True))
    for index, generator in targets.items():
        value = 1.0
        for source in generator.sources:
            value *= values[source]
        values[index] = value
    return tuple(values[i] for i in range(factor_count))


def defining_words(generators: tuple[Generator, ...]) -> list[Word]:
    """
    List every word of the defining relation.

    :param tuple[Generator, ...] generators: The generators.
    :returns: The words: each non-empty product of generator words.
    :rtype: list[Word]
    """
    base_words = [
        frozenset((generator.target, *generator.sources))
        for generator in generators
    ]
    words: list[Word] = []
    for size in range(1, len(base_words) + 1):
        for chosen in combinations(base_words, size):
            words.append(multiply(chosen))
    return words


def multiply(words: tuple[Word, ...]) -> Word:
    """
    Multiply effect words: letters that appear twice cancel.

    :param tuple[Word, ...] words: The words.
    :returns: The product.
    :rtype: Word
    """
    product: Word = frozenset()
    for word in words:
        product = product ^ word
    return product


def alias_groups(
    factor_count: int, defining: list[Word]
) -> tuple[AliasGroup, ...]:
    """
    List what each main and two-factor effect is mixed with.

    :param int factor_count: How many factors.
    :param list[Word] defining: The defining relation.
    :returns: One group per effect, mains first.
    :rtype: tuple[AliasGroup, ...]
    """
    effects: list[Word] = [frozenset((i,)) for i in range(factor_count)]
    effects += [
        frozenset(pair) for pair in combinations(range(factor_count), 2)
    ]
    return tuple(alias_of(effect, defining) for effect in effects)


def alias_of(effect: Word, defining: list[Word]) -> AliasGroup:
    """
    Find the labels mixed with one effect.

    :param Word effect: The effect.
    :param list[Word] defining: The defining relation.
    :returns: The effect and its other labels, short ones first.
    :rtype: AliasGroup
    """
    mixed = {effect ^ word for word in defining}
    mixed.discard(effect)
    mixed.discard(frozenset())
    ordered = sorted(mixed, key=lambda word: (len(word), sorted(word)))
    return AliasGroup(label(effect), tuple(label(word) for word in ordered))


def label(word: Word) -> str:
    """
    Write an effect as letters.

    :param Word word: Factor indexes.
    :returns: Letters in factor order, such as `"AB"`.
    :rtype: str
    """
    return "".join(chr(ord("A") + index) for index in sorted(word))
