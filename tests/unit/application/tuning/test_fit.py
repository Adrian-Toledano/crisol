"""Tests for the least squares fit with a block term.

The file is ordered constants, then tests.
"""

import pytest

from crisol.application.tuning.error import PureError
from crisol.application.tuning.fit import (
    LinearFit,
    block_column,
    coefficients_of,
    effect_bar,
    fit_linear,
    fit_model,
    independent,
    invert,
    is_strong,
    kept_terms,
    remainder,
    solve_least_squares,
)
from crisol.domain.tuning_runs import (
    AliasGroup,
    FittedModel,
    RunKind,
    RunStatus,
)
from tests.unit.application.tuning.analysis_support import (
    corners,
    make_plan,
    make_record,
    make_records,
)

NAMES_AB = ("a", "b")
VALUES_AB = [10.0, 20.0, 14.0, 30.0]
REPLICATED_VALUES = [10.0, 20.0, 14.0, 30.0, 12.0, 22.0, 14.0, 28.0]
THIRD_ROWS = [
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (1.0, 1.0, 1.0),
]
THIRD_ALIASES = (
    AliasGroup("A", ("BC",)),
    AliasGroup("B", ("AC",)),
    AliasGroup("C", ("AB",)),
)


def estimates(model: FittedModel) -> dict[str, float]:
    """
    Index the coefficient estimates by term.

    :param FittedModel model: The model.
    :returns: A mapping from term to estimate.
    :rtype: dict[str, float]
    """
    return {c.term: c.estimate for c in model.coefficients}


def test_solver_fits_a_line_and_returns_the_inverse_diagonal() -> None:
    """
    A three-point line is solved exactly.

    :returns: None. A pass means the intercept is 1, the slope 2 and the
        diagonal of (X'X) inverse is 5/6 and 1/2, as worked by hand.
    :rtype: None
    """
    matrix = [[1.0, 0.0], [1.0, 1.0], [1.0, 2.0]]
    beta, diag = solve_least_squares(matrix, [1.0, 3.0, 5.0])
    assert beta == pytest.approx([1.0, 2.0])
    assert diag == pytest.approx([5 / 6, 1 / 2])


def test_solver_minimizes_the_squared_error_when_not_exact() -> None:
    """
    Points off the line give the least squares line.

    :returns: None. A pass means y = 0, 1, 1 on x = 0, 1, 2 gives slope
        0.5 and intercept 1/6.
    :rtype: None
    """
    matrix = [[1.0, 0.0], [1.0, 1.0], [1.0, 2.0]]
    beta, _ = solve_least_squares(matrix, [0.0, 1.0, 1.0])
    assert beta == pytest.approx([1 / 6, 0.5])


def test_solver_refuses_a_repeated_column() -> None:
    """
    Two equal columns cannot be told apart.

    :returns: None. A pass means ValueError is raised.
    :rtype: None
    """
    matrix = [[1.0, 1.0], [1.0, 1.0], [1.0, 1.0]]
    with pytest.raises(ValueError, match="singular"):
        solve_least_squares(matrix, [1.0, 2.0, 3.0])


def test_fit_matches_the_hand_computed_coefficients() -> None:
    """
    A 2x2 design fits its four coefficients exactly.

    :returns: None. A pass means 18.5, 6.5, 3.5 and 1.5, and no
        residual degrees of freedom.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    model = fit_model(plan, records, "tps")
    found = estimates(model)
    assert found["intercept"] == pytest.approx(18.5)
    assert found["a"] == pytest.approx(6.5)
    assert found["b"] == pytest.approx(3.5)
    assert found["a*b"] == pytest.approx(1.5)
    assert model.residual_df == 0
    assert model.run_count == 4


def test_fit_residuals_are_the_distance_from_the_cell_mean() -> None:
    """
    With replicates the residual is the value minus its cell mean.

    :returns: None. A pass means the residuals are -1, 1, 0 and so on as
        worked by hand, and four degrees of freedom remain.
    :rtype: None
    """
    points = corners(2) + corners(2)
    records = make_records(points, REPLICATED_VALUES)
    plan = make_plan(NAMES_AB, records)
    detail = fit_linear(plan, records, "tps")
    expected = [-1.0, -1.0, 0.0, 1.0, 1.0, 1.0, 0.0, -1.0]
    assert [r for _, r in detail.residuals] == pytest.approx(expected)
    assert [o for o, _ in detail.residuals] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert fit_model(plan, records, "tps").residual_df == 4


def test_a_block_term_absorbs_a_shift_between_blocks() -> None:
    """
    A constant shift of the second block does not move the effects.

    :returns: None. A pass means the block coefficient is 2.5 and the
        factor coefficients stay as without the shift.
    :rtype: None
    """
    first = make_records(corners(2), VALUES_AB, block=1)
    shifted = [v + 5.0 for v in VALUES_AB]
    second = make_records(corners(2), shifted, block=2)
    for index, record in enumerate(second):
        second[index] = make_record(
            5 + index, record.planned.coded, shifted[index], block=2
        )
    records = first + second
    plan = make_plan(NAMES_AB, records, blocks=2)
    found = estimates(fit_model(plan, records, "tps"))
    assert found["block"] == pytest.approx(2.5)
    assert found["a"] == pytest.approx(6.5)
    assert found["intercept"] == pytest.approx(21.0)


def test_there_is_no_block_term_with_one_block() -> None:
    """
    A single block adds no term.

    :returns: None. A pass means "block" is not a coefficient.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    assert "block" not in estimates(fit_model(plan, records, "tps"))


def test_a_fraction_fits_without_the_duplicate_interactions() -> None:
    """
    Aliased interactions are not fitted and the alias is named.

    :returns: None. A pass means the terms are the intercept and a, b, c,
        and a lists b*c as its alias.
    :rtype: None
    """
    records = make_records(THIRD_ROWS, VALUES_AB)
    plan = make_plan(
        ("a", "b", "c"), records, aliases=THIRD_ALIASES, resolution=3
    )
    model = fit_model(plan, records, "tps")
    assert [c.term for c in model.coefficients] == [
        "intercept",
        "a",
        "b",
        "c",
    ]
    by_name = {c.term: c for c in model.coefficients}
    assert by_name["a"].aliases == ("b*c",)


def test_centers_are_fitted_and_other_runs_are_left_out() -> None:
    """
    Center runs count; failed, dirty, baseline and valueless runs do not.

    :returns: None. A pass means run_count is 5 and the coefficient of a
        is unchanged.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    centre = make_record(5, (0.0, 0.0), 18.5, kind=RunKind.CENTER)
    ignored = [
        make_record(6, (1.0, 1.0), 99.0, status=RunStatus.FAILED),
        make_record(7, (1.0, 1.0), 99.0, status=RunStatus.DIRTY),
        make_record(8, (0.0, 0.0), 99.0, kind=RunKind.BASELINE),
        make_record(9, (1.0, 1.0), None),
    ]
    plan = make_plan(NAMES_AB, records)
    model = fit_model(plan, [*records, centre, *ignored], "tps")
    assert model.run_count == 5
    assert estimates(model)["a"] == pytest.approx(6.5)


def test_fit_refuses_when_there_are_no_usable_runs() -> None:
    """
    Nothing to fit is an error that names the response.

    :returns: None. A pass means ValueError.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    with pytest.raises(ValueError, match="nope"):
        fit_model(plan, records, "nope")


def test_fit_without_pure_error_has_no_t_ratios() -> None:
    """
    A single pass has no noise estimate, so nothing is judged.

    :returns: None. A pass means std_error and t_ratio are None and every
        term is kept.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plan = make_plan(NAMES_AB, records)
    model = fit_model(plan, records, "tps")
    assert all(c.std_error is None for c in model.coefficients)
    assert all(c.t_ratio is None for c in model.coefficients)
    assert all(c.kept for c in model.coefficients)
    assert model.pure_error_sd is None


def replicated_cells(cells: list[float], noise: float) -> list[float]:
    """
    Build two replicates of four cell means, one noise up, one down.

    :param list[float] cells: The four cell means in standard order.
    :param float noise: The offset added to the first replicate and taken
        from the second.
    :returns: Eight values.
    :rtype: list[float]
    """
    return [c + noise for c in cells] + [c - noise for c in cells]


def fit_cells(cells: list[float], noise: float) -> FittedModel:
    """
    Fit two replicates of the 2x2 corners.

    :param list[float] cells: The four cell means.
    :param float noise: The replicate offset.
    :returns: The fitted model.
    :rtype: FittedModel
    """
    points = corners(2) + corners(2)
    records = make_records(points, replicated_cells(cells, noise))
    return fit_model(make_plan(NAMES_AB, records), records, "tps")


def test_t_ratios_come_from_the_pure_error() -> None:
    """
    Standard errors and t ratios follow from the replicates.

    :returns: None. A pass means pure error sd sqrt(1.5) on 4 degrees,
        a standard error of sd/sqrt(8) and t of 6.25/se for a.
    :rtype: None
    """
    points = corners(2) + corners(2)
    records = make_records(points, REPLICATED_VALUES)
    model = fit_model(make_plan(NAMES_AB, records), records, "tps")
    by_name = {c.term: c for c in model.coefficients}
    se = 1.5**0.5 / 8**0.5
    assert model.pure_error_df == 4
    assert model.pure_error_sd == pytest.approx(1.5**0.5)
    assert by_name["a"].std_error == pytest.approx(se)
    assert by_name["a"].t_ratio == pytest.approx(6.25 / se)
    assert by_name["a*b"].t_ratio == pytest.approx(1.25 / se)


def test_effect_bar_is_the_table_value_times_the_effect_error() -> None:
    """
    The smallest visible effect is t(4 df) times twice the coefficient se.

    :returns: None. A pass means 2.776 * 2 * sd / sqrt(8).
    :rtype: None
    """
    single = make_records(corners(2), VALUES_AB)
    alone = fit_model(make_plan(NAMES_AB, single), single, "tps")
    assert alone.effect_bar is None
    points = corners(2) + corners(2)
    records = make_records(points, REPLICATED_VALUES)
    model = fit_model(make_plan(NAMES_AB, records), records, "tps")
    expected = 2.776 * 2 * 1.5**0.5 / 8**0.5
    assert model.effect_bar == pytest.approx(expected)


def test_terms_under_two_t_are_dropped() -> None:
    """
    A small interaction is not kept; the large mains are.

    :returns: None. A pass means a*b has t 1.0 and is not kept.
    :rtype: None
    """
    model = fit_cells([12.5, 21.5, 18.5, 28.5], 0.5)
    by_name = {c.term: c for c in model.coefficients}
    assert by_name["a*b"].t_ratio == pytest.approx(1.0)
    assert not by_name["a*b"].kept
    assert by_name["a"].kept
    assert by_name["b"].kept


def test_a_main_effect_stays_when_its_interaction_is_kept() -> None:
    """
    Hierarchy: b has no effect of its own but takes part in a*b.

    :returns: None. A pass means b has t near 0 yet is kept.
    :rtype: None
    """
    model = fit_cells([18.0, 22.0, 12.0, 28.0], 0.5)
    by_name = {c.term: c for c in model.coefficients}
    assert by_name["a*b"].kept
    assert by_name["b"].t_ratio == pytest.approx(0.0, abs=1e-9)
    assert by_name["b"].kept


def test_intercept_is_always_kept() -> None:
    """
    The intercept is never judged by t.

    :returns: None. A pass means it is kept.
    :rtype: None
    """
    model = fit_cells([12.5, 21.5, 18.5, 28.5], 0.5)
    by_name = {c.term: c for c in model.coefficients}
    assert by_name["intercept"].kept


def test_zero_noise_keeps_only_nonzero_terms_without_a_t_ratio() -> None:
    """
    A deterministic response has no t ratio; a zero term is dropped.

    :returns: None. A pass means t is None, a is kept and b (zero) is not.
    :rtype: None
    """
    model = fit_cells([10.0, 20.0, 10.0, 20.0], 0.0)
    by_name = {c.term: c for c in model.coefficients}
    assert model.pure_error_sd == 0.0
    assert by_name["a"].t_ratio is None
    assert by_name["a"].kept
    assert not by_name["b"].kept


def bare_fit(
    terms: tuple[str, ...],
    inverse_diag: tuple[float, ...],
    runs: int = 0,
) -> LinearFit:
    """
    Build a fit that only carries terms and the inverse diagonal.

    :param tuple[str, ...] terms: The term names.
    :param tuple[float, ...] inverse_diag: One value per term.
    :param int runs: How many records `used` holds.
    :returns: The fit.
    :rtype: LinearFit
    """
    used = tuple(make_record(i + 1, (1.0, 1.0), 1.0) for i in range(runs))
    return LinearFit(
        response="tps",
        terms=terms,
        estimates=tuple(1.0 for _ in terms),
        inverse_diag=inverse_diag,
        residuals=(),
        used=used,
    )


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [(1.99, False), (2.0, True), (2.01, True), (-2.0, True), (-1.99, False)],
)
def test_keep_rule_cuts_at_exactly_two(ratio: float, expected: bool) -> None:
    """
    A term stays when the size of its t ratio reaches 2.

    :param float ratio: The t ratio.
    :param bool expected: Whether the term is strong.
    :returns: None. A pass means 2 and -2 stay, 1.99 does not.
    :rtype: None
    """
    assert is_strong(1.0, ratio, PureError(sd=1.0, df=4)) is expected


@pytest.mark.parametrize(
    ("estimate", "expected"),
    [
        (0.0, False),
        (1e-13, False),
        (1e-12, False),
        (-1e-13, False),
        (1e-11, True),
        (-1e-11, True),
    ],
)
def test_zero_noise_keeps_a_term_only_above_the_zero_floor(
    estimate: float, expected: bool
) -> None:
    """
    With exactly zero noise the estimate itself is judged.

    :param float estimate: The coefficient.
    :param bool expected: Whether the term is strong.
    :returns: None. A pass means 1e-11 stays and 1e-13 does not.
    :rtype: None
    """
    assert is_strong(estimate, None, PureError(sd=0.0, df=3)) is expected


def test_without_noise_every_term_is_strong() -> None:
    """
    No noise estimate means nothing can be dropped.

    :returns: None. A pass means a zero estimate with no ratio is kept.
    :rtype: None
    """
    assert is_strong(0.0, None, PureError(sd=None, df=0))


def test_kept_terms_add_the_mains_of_a_kept_interaction() -> None:
    """
    A weak main stays when its interaction is strong; a weak term goes.

    :returns: None. A pass means a, b and a*b stay and c goes.
    :rtype: None
    """
    judged: list[tuple[str, float, float | None, float | None]] = [
        ("intercept", 1.0, 0.1, 10.0),
        ("a", 0.1, 0.1, 1.0),
        ("b", 0.1, 0.1, 1.0),
        ("c", 0.1, 0.1, 1.0),
        ("a*b", 5.0, 0.1, 50.0),
    ]
    kept = kept_terms(judged, PureError(sd=1.0, df=4))
    assert kept == {"intercept", "a", "b", "a*b"}


def test_kept_terms_always_keep_the_intercept_and_the_block() -> None:
    """
    The intercept and the block stay whatever their ratio.

    :returns: None. A pass means both stay with a ratio of zero.
    :rtype: None
    """
    judged: list[tuple[str, float, float | None, float | None]] = [
        ("intercept", 0.0, 1.0, 0.0),
        ("block", 0.0, 1.0, 0.0),
        ("a", 0.0, 1.0, 0.0),
    ]
    kept = kept_terms(judged, PureError(sd=1.0, df=4))
    assert kept == {"intercept", "block"}


def test_a_fit_without_replicates_keeps_every_term_including_the_block() -> (
    None
):
    """
    A single run per corner has no pure error, so no term is dropped.

    :returns: None. A pass means no noise, a block term and all kept.
    :rtype: None
    """
    points = corners(3)
    values = [3.0, 9.0, 4.0, 1.0, 7.0, 2.0, 8.0, 5.0]
    records = [
        make_record(i + 1, point, value, block=1 if i < 4 else 2)
        for i, (point, value) in enumerate(zip(points, values, strict=True))
    ]
    model = fit_model(make_plan(("a", "b", "c"), records, 2), records, "tps")
    terms = [c.term for c in model.coefficients]
    assert model.pure_error_sd is None
    assert "block" in terms
    assert "intercept" in terms
    assert all(c.kept for c in model.coefficients)


def test_coefficients_carry_error_ratio_and_aliases() -> None:
    """
    Each coefficient gets sd times the root of its inverse diagonal.

    :returns: None. A pass means errors 2 and 1, ratios 1.5 and 4, and
        the alias list of the term that has one.
    :rtype: None
    """
    detail = LinearFit(
        response="tps",
        terms=("intercept", "a"),
        estimates=(3.0, 4.0),
        inverse_diag=(4.0, 1.0),
        residuals=(),
        used=(),
    )
    found = coefficients_of(detail, {"a": ("b*c",)}, PureError(sd=1.0, df=3))
    assert [c.std_error for c in found] == [2.0, 1.0]
    assert [c.t_ratio for c in found] == [1.5, 4.0]
    assert [c.kept for c in found] == [True, True]
    assert found[1].aliases == ("b*c",)
    assert found[0].aliases == ()


def test_a_zero_noise_fit_has_no_ratio_and_drops_a_zero_estimate() -> None:
    """
    Zero noise gives a zero error and no ratio; zero estimates are cut.

    :returns: None. A pass means a is kept at 1e-11 and b is not at 1e-13.
    :rtype: None
    """
    detail = LinearFit(
        response="tps",
        terms=("intercept", "a", "b"),
        estimates=(5.0, 1e-11, 1e-13),
        inverse_diag=(1.0, 1.0, 1.0),
        residuals=(),
        used=(),
    )
    found = coefficients_of(detail, {}, PureError(sd=0.0, df=3))
    assert [c.t_ratio for c in found] == [None, None, None]
    assert [c.kept for c in found] == [True, True, False]


def test_effect_bar_uses_the_least_precise_factor_term() -> None:
    """
    The bar takes the largest inverse diagonal among factor terms only.

    :returns: None. A pass means t(4) * 2 * sd * sqrt(0.2) with the
        intercept and block diagonals (large) ignored.
    :rtype: None
    """
    detail = bare_fit(
        ("intercept", "block", "a", "b", "a*b"), (9.0, 8.0, 0.1, 0.2, 0.05)
    )
    bar = effect_bar(detail, PureError(sd=3.0, df=4))
    assert bar == pytest.approx(2.776 * 2 * 3.0 * 0.2**0.5)


def test_effect_bar_is_unknown_without_noise_or_factor_terms() -> None:
    """
    No noise, or only the intercept and block, gives no bar.

    :returns: None. A pass means None in both cases.
    :rtype: None
    """
    full = bare_fit(("intercept", "a"), (1.0, 1.0))
    only = bare_fit(("intercept", "block"), (1.0, 1.0))
    assert effect_bar(full, PureError(sd=None, df=0)) is None
    assert effect_bar(only, PureError(sd=1.0, df=3)) is None


def test_residual_df_is_runs_minus_terms_and_never_negative() -> None:
    """
    The residual degrees of freedom are floored at zero.

    :returns: None. A pass means 5 runs and 3 terms give 2, 2 and 3 give 0.
    :rtype: None
    """
    assert bare_fit(("a", "b", "c"), (1.0, 1.0, 1.0), runs=5).residual_df == 2
    assert bare_fit(("a", "b", "c"), (1.0, 1.0, 1.0), runs=3).residual_df == 0
    assert bare_fit(("a", "b", "c"), (1.0, 1.0, 1.0), runs=2).residual_df == 0


def test_independent_stops_at_the_number_of_runs() -> None:
    """
    With fewer runs than terms the later columns are cut.

    :returns: None. A pass means two of three independent columns stay for
        a limit of 2, and all three for a limit of 3.
    :rtype: None
    """
    names = ["x", "y", "z"]
    columns = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    assert independent(names, columns, 2)[0] == ["x", "y"]
    assert independent(names, columns, 3)[0] == ["x", "y", "z"]


def test_independent_skips_a_repeated_column() -> None:
    """
    A column equal to an earlier one is left out, not counted.

    :returns: None. A pass means the repeat is skipped and the next stays.
    :rtype: None
    """
    names = ["x", "same", "z"]
    columns = [[1.0, 0.0], [2.0, 0.0], [0.0, 1.0]]
    assert independent(names, columns, 5)[0] == ["x", "z"]


@pytest.mark.parametrize(
    ("column", "kept"),
    [
        ([1e-10, 0.0], False),
        ([1e-8, 0.0], True),
        ([0.0, 0.0], False),
        ([1e6, 1e-4], False),
        ([1e6, 1e-1], True),
    ],
)
def test_remainder_drops_a_column_with_nothing_left(
    column: list[float], kept: bool
) -> None:
    """
    A column is dropped when what is left is under 1e-9 of its size.

    :param list[float] column: The column.
    :param bool kept: Whether a remainder is returned.
    :returns: None. A pass means tiny columns go and large ones stay.
    :rtype: None
    """
    basis = [[1.0, 0.0]] if column[0] == 1e6 else []
    assert (remainder(column, basis) is not None) is kept


def test_remainder_returns_a_unit_vector_without_the_basis() -> None:
    """
    What the basis explains is removed and the rest is scaled to 1.

    :returns: None. A pass means [3, 4] less the x axis gives [0, 1].
    :rtype: None
    """
    assert remainder([3.0, 4.0], [[1.0, 0.0]]) == pytest.approx([0.0, 1.0])
    assert remainder([3.0, 4.0], []) == pytest.approx([0.6, 0.8])


def test_invert_finds_the_inverse_with_a_zero_first_pivot() -> None:
    """
    Partial pivoting handles a zero on the diagonal.

    :returns: None. A pass means the known inverses of two matrices.
    :rtype: None
    """
    swap = invert([[0.0, 1.0], [1.0, 0.0]])
    plain = invert([[1.0, 2.0], [3.0, 4.0]])
    assert swap[0] + swap[1] == pytest.approx([0.0, 1.0, 1.0, 0.0])
    assert plain[0] + plain[1] == pytest.approx([-2.0, 1.0, 1.5, -0.5])


def test_invert_accepts_a_small_pivot_and_refuses_a_tiny_one() -> None:
    """
    The singular cut sits at 1e-9.

    :returns: None. A pass means 1e-8 inverts and 1e-10 raises.
    :rtype: None
    """
    assert invert([[1e-8, 0.0], [0.0, 1.0]])[0][0] == pytest.approx(1e8)
    with pytest.raises(ValueError, match="singular"):
        invert([[1e-10, 0.0], [0.0, 1.0]])
    with pytest.raises(ValueError, match="singular"):
        invert([[1.0, 0.0], [0.0, 0.0]])


def test_terms_come_from_the_corners_when_centers_are_present() -> None:
    """
    Center runs add no terms of their own.

    :returns: None. A pass means the same terms with and without centers.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    plain = fit_linear(make_plan(NAMES_AB, records), records, "tps")
    centre = make_record(5, (0.0, 0.0), 18.5, kind=RunKind.CENTER)
    both = [*records, centre]
    mixed = fit_linear(make_plan(NAMES_AB, both), both, "tps")
    assert mixed.terms == plain.terms == ("intercept", "a", "b", "a*b")


def test_a_linear_fit_carries_the_response_name() -> None:
    """
    The raw fit names the response it was made for.

    :returns: None. A pass means the name is the one asked for.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    detail = fit_linear(make_plan(NAMES_AB, records), records, "tps")
    assert detail.response == "tps"


def test_three_blocks_are_coded_from_minus_one_to_one() -> None:
    """
    The block column spreads the blocks evenly over -1 to +1.

    :returns: None. A pass means blocks 1, 2, 3 give -1, 0, +1 and 2, 4
        give -1, +1.
    :rtype: None
    """
    three = [
        make_record(i + 1, (1.0, 1.0), 1.0, block=i + 1) for i in range(3)
    ]
    assert block_column(three) == [-1.0, 0.0, 1.0]
    two = [
        make_record(1, (1.0, 1.0), 1.0, block=2),
        make_record(2, (1.0, 1.0), 1.0, block=4),
    ]
    assert block_column(two) == [-1.0, 1.0]


def test_a_pivot_exactly_at_the_floor_is_accepted() -> None:
    """
    The singular cut is strictly below 1e-9, and the message is exact.

    :returns: None. A pass means 1e-9 inverts and 1e-10 raises with the
        whole message.
    :rtype: None
    """
    assert invert([[1e-9, 0.0], [0.0, 1.0]])[0][0] == pytest.approx(1e9)
    with pytest.raises(ValueError, match=r"^the matrix is singular$"):
        invert([[1e-10, 0.0], [0.0, 1.0]])


def test_remainder_cut_depends_on_the_size_of_the_column() -> None:
    """
    A column is cut only when what is left is at most 1e-9 of its size
    (or of 1 for a small column).

    :returns: None. A pass means a remainder of 1.8e-9 on a column of
        size 1.5 is kept, and one of exactly 1e-9 on a small column is
        cut.
    :rtype: None
    """
    basis = [[1.0, 0.0]]
    assert remainder([1.5, 1.8e-9], basis) is not None
    assert remainder([1e-9, 0.0], []) is None


def test_a_fitted_model_carries_the_response_name() -> None:
    """
    The described model names the response it was fitted for.

    :returns: None. A pass means the name is the one asked for.
    :rtype: None
    """
    records = make_records(corners(2), VALUES_AB)
    model = fit_model(make_plan(NAMES_AB, records), records, "tps")
    assert model.response == "tps"
