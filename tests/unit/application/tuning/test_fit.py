"""Tests for the least squares fit with a block term.

The file is ordered constants, then tests.
"""

import pytest

from crisol.application.tuning.fit import (
    fit_linear,
    fit_model,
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
