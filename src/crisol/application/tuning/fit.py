"""Least squares fit of a straight-line model with a block term.

The model per response is an intercept, a block term when the runs sit in
more than one block, the main effects and the two-factor interactions the
design can separate. The solver is written by hand (Gauss-Jordan with
partial pivoting on the normal equations): the factors are coded -1, 0 and
+1, so the matrix is small and well behaved.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from math import sqrt

from crisol.application.tuning.effects import (
    TERM_JOIN,
    alias_map,
    distinct_terms,
    term_name,
    term_value,
)
from crisol.application.tuning.error import (
    PureError,
    pure_error,
    t_critical,
)
from crisol.domain.tuning_runs import (
    Coefficient,
    DesignPlan,
    FittedModel,
    RunKind,
    RunRecord,
)

INTERCEPT = "intercept"
BLOCK = "block"
PIVOT_FLOOR = 1e-9
ALWAYS_KEPT = (INTERCEPT, BLOCK)
KEEP_T = 2.0
ZERO_ESTIMATE = 1e-12
FITTED_KINDS = (RunKind.CORNER, RunKind.CENTER)


@dataclass(frozen=True, slots=True)
class LinearFit:
    """
    The raw result of one least squares fit.

    :ivar str response: The response name.
    :ivar tuple[str, ...] terms: The fitted terms in column order.
    :ivar tuple[float, ...] estimates: One coefficient per term.
    :ivar tuple[float, ...] inverse_diag: The diagonal of (X'X) inverse;
        times the noise variance it is each coefficient's variance.
    :ivar tuple[tuple[int, float], ...] residuals: (run order, measured
        minus fitted) pairs in run order.
    :ivar tuple[RunRecord, ...] used: The runs fitted, in run order.
    """

    response: str
    terms: tuple[str, ...]
    estimates: tuple[float, ...]
    inverse_diag: tuple[float, ...]
    residuals: tuple[tuple[int, float], ...]
    used: tuple[RunRecord, ...]

    @property
    def residual_df(self) -> int:
        """
        Count the residual degrees of freedom.

        :returns: Runs minus terms, zero or more.
        :rtype: int
        """
        return max(len(self.used) - len(self.terms), 0)


def fit_model(
    plan: DesignPlan, records: list[RunRecord], response: str
) -> FittedModel:
    """
    Fit one response and describe the result.

    :param DesignPlan plan: The design, for names and alias groups.
    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: The fitted model.
    :rtype: FittedModel
    :raises ValueError: If no usable run measured the response.
    """
    detail = fit_linear(plan, records, response)
    noise = pure_error(list(detail.used), response)
    coefficients = coefficients_of(detail, alias_map(plan), noise)
    return FittedModel(
        response=response,
        coefficients=coefficients,
        pure_error_sd=noise.sd,
        pure_error_df=noise.df,
        residual_df=detail.residual_df,
        run_count=len(detail.used),
        effect_bar=effect_bar(detail, noise),
    )


def coefficients_of(
    detail: LinearFit,
    aliases: dict[str, tuple[str, ...]],
    noise: PureError,
) -> tuple[Coefficient, ...]:
    """
    Judge each term by its t ratio and apply the keep rule.

    :param LinearFit detail: The raw fit.
    :param dict[str, tuple[str, ...]] aliases: Aliases by term name.
    :param PureError noise: The pure error.
    :returns: One coefficient per term.
    :rtype: tuple[Coefficient, ...]
    """
    judged = []
    for term, estimate, inverse in zip(
        detail.terms, detail.estimates, detail.inverse_diag, strict=True
    ):
        error = None if noise.sd is None else noise.sd * sqrt(inverse)
        ratio = t_ratio_of(estimate, error)
        judged.append((term, estimate, error, ratio))
    kept = kept_terms(judged, noise)
    return tuple(
        Coefficient(
            term=term,
            estimate=estimate,
            std_error=error,
            t_ratio=ratio,
            kept=term in kept,
            aliases=aliases.get(term, ()),
        )
        for term, estimate, error, ratio in judged
    )


def t_ratio_of(estimate: float, error: float | None) -> float | None:
    """
    Divide an estimate by its standard error.

    :param float estimate: The coefficient.
    :param float | None error: Its standard error.
    :returns: The ratio, or None when there is no error or it is zero.
    :rtype: float | None
    """
    if error is None or error == 0.0:
        return None
    return estimate / error


def kept_terms(
    judged: list[tuple[str, float, float | None, float | None]],
    noise: PureError,
) -> set[str]:
    """
    Choose the terms that stay: strong ones and the mains they need.

    Without a noise estimate nothing can be judged, so every term stays.
    With exactly zero noise a term stays when it is not zero.

    :param list judged: (term, estimate, error, ratio) per term.
    :param PureError noise: The pure error.
    :returns: The kept term names.
    :rtype: set[str]
    """
    strong = {
        term
        for term, estimate, _, ratio in judged
        if term in ALWAYS_KEPT or is_strong(estimate, ratio, noise)
    }
    needed = {
        part
        for term in strong
        if TERM_JOIN in term
        for part in term.split(TERM_JOIN)
    }
    return strong | needed


def is_strong(estimate: float, ratio: float | None, noise: PureError) -> bool:
    """
    Decide whether one term stands out from the noise.

    :param float estimate: The coefficient.
    :param float | None ratio: Its t ratio, or None.
    :param PureError noise: The pure error.
    :returns: True when |t| is at least 2, or the noise is zero and the
        estimate is not, or there is no noise estimate.
    :rtype: bool
    """
    if noise.sd is None:
        return True
    if ratio is None:
        return abs(estimate) > ZERO_ESTIMATE
    return abs(ratio) >= KEEP_T


def effect_bar(detail: LinearFit, noise: PureError) -> float | None:
    """
    Find the smallest effect the design can tell from noise.

    An effect is twice a coefficient, so its error is twice the
    coefficient's; the bar is the table t value for the pure error times it,
    for the least precise factor term.

    :param LinearFit detail: The raw fit.
    :param PureError noise: The pure error.
    :returns: The bar in the response's units, or None without noise.
    :rtype: float | None
    """
    if noise.sd is None:
        return None
    spreads = [
        inverse
        for term, inverse in zip(
            detail.terms, detail.inverse_diag, strict=True
        )
        if term not in ALWAYS_KEPT
    ]
    if not spreads:
        return None
    return t_critical(noise.df) * 2 * noise.sd * sqrt(max(spreads))


def fit_linear(
    plan: DesignPlan, records: list[RunRecord], response: str
) -> LinearFit:
    """
    Solve the least squares problem for one response.

    :param DesignPlan plan: The design, for the factor names.
    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: The terms, estimates, residuals and the runs used.
    :rtype: LinearFit
    :raises ValueError: If no usable run measured the response.
    """
    used = fitted_runs(records, response)
    if not used:
        raise ValueError(f"no usable run measured {response}")
    names, columns = model_columns(plan, used)
    rows = [[column[i] for column in columns] for i in range(len(used))]
    values = [value_of(run, response) for run in used]
    beta, diag = solve_least_squares(rows, values)
    residuals = tuple(
        (
            run.planned.order,
            y - sum(b * x for b, x in zip(beta, row, strict=True)),
        )
        for run, y, row in zip(used, values, rows, strict=True)
    )
    return LinearFit(
        response=response,
        terms=tuple(names),
        estimates=tuple(beta),
        inverse_diag=tuple(diag),
        residuals=residuals,
        used=tuple(used),
    )


def fitted_runs(records: list[RunRecord], response: str) -> list[RunRecord]:
    """
    Pick the runs the fit uses, in run order.

    :param list[RunRecord] records: The measured runs.
    :param str response: The response name.
    :returns: Usable corner and center runs that measured the response.
    :rtype: list[RunRecord]
    """
    picked = [
        record
        for record in records
        if record.usable
        and record.planned.kind in FITTED_KINDS
        and record.value(response) is not None
    ]
    return sorted(picked, key=lambda record: record.planned.order)


def value_of(run: RunRecord, response: str) -> float:
    """
    Read a response that is known to be present.

    :param RunRecord run: The run.
    :param str response: The response name.
    :returns: The value.
    :rtype: float
    :raises ValueError: If the run has no value.
    """
    value = run.value(response)
    if value is None:
        raise ValueError(f"run {run.planned.order} has no {response}")
    return value


def model_columns(
    plan: DesignPlan, used: list[RunRecord]
) -> tuple[list[str], list[list[float]]]:
    """
    Build the model columns and keep only the independent ones.

    Interactions come last, so when there are fewer runs than terms they
    are the ones cut.

    :param DesignPlan plan: The design.
    :param list[RunRecord] used: The runs fitted.
    :returns: The term names and one column of values per term.
    :rtype: tuple[list[str], list[list[float]]]
    """
    points = [run.planned.coded for run in used]
    names = [INTERCEPT]
    columns = [[1.0] * len(used)]
    block = block_column(used)
    if block is not None:
        names.append(BLOCK)
        columns.append(block)
    corners = [
        run.planned.coded for run in used if run.planned.kind is RunKind.CORNER
    ]
    for term in distinct_terms(len(plan.factor_names), corners or points):
        names.append(term_name(plan.factor_names, term))
        columns.append([term_value(term, point) for point in points])
    return independent(names, columns, len(used))


def block_column(used: list[RunRecord]) -> list[float] | None:
    """
    Code the block of each run from -1 to +1, or give none for one block.

    :param list[RunRecord] used: The runs fitted.
    :returns: One value per run, or None when all runs share a block.
    :rtype: list[float] | None
    """
    blocks = [run.planned.block for run in used]
    low, high = min(blocks), max(blocks)
    if low == high:
        return None
    span = high - low
    return [-1.0 + 2.0 * (block - low) / span for block in blocks]


def independent(
    names: list[str], columns: list[list[float]], limit: int
) -> tuple[list[str], list[list[float]]]:
    """
    Drop columns that repeat what earlier ones span, up to `limit` columns.

    :param list[str] names: The term names.
    :param list[list[float]] columns: The columns.
    :param int limit: The most columns to keep (the number of runs).
    :returns: The kept names and columns.
    :rtype: tuple[list[str], list[list[float]]]
    """
    basis: list[list[float]] = []
    kept_names: list[str] = []
    kept_columns: list[list[float]] = []
    for name, column in zip(names, columns, strict=True):
        if len(kept_names) >= limit:
            break
        rest = remainder(column, basis)
        if rest is None:
            continue
        basis.append(rest)
        kept_names.append(name)
        kept_columns.append(column)
    return kept_names, kept_columns


def remainder(
    column: list[float], basis: list[list[float]]
) -> list[float] | None:
    """
    Remove from a column what the unit basis vectors explain.

    :param list[float] column: The column.
    :param list[list[float]] basis: Unit vectors from earlier columns.
    :returns: The unit remainder, or None when nothing is left.
    :rtype: list[float] | None
    """
    rest = list(column)
    for unit in basis:
        shared = sum(r * u for r, u in zip(rest, unit, strict=True))
        rest = [r - shared * u for r, u in zip(rest, unit, strict=True)]
    size = sum(r * r for r in rest) ** 0.5
    original = sum(c * c for c in column) ** 0.5
    if size <= PIVOT_FLOOR * max(original, 1.0):
        return None
    return [r / size for r in rest]


def solve_least_squares(
    rows: list[list[float]], values: list[float]
) -> tuple[list[float], list[float]]:
    """
    Solve (X'X) b = X'y and give the diagonal of (X'X) inverse.

    :param list[list[float]] rows: The matrix X, one row per run.
    :param list[float] values: The measured values y.
    :returns: The coefficients and the diagonal of (X'X) inverse.
    :rtype: tuple[list[float], list[float]]
    :raises ValueError: If X'X is singular.
    """
    size = len(rows[0])
    gram = [
        [sum(row[i] * row[j] for row in rows) for j in range(size)]
        for i in range(size)
    ]
    inverse = invert(gram)
    xty = [
        sum(row[i] * y for row, y in zip(rows, values, strict=True))
        for i in range(size)
    ]
    beta = [
        sum(inverse[i][j] * xty[j] for j in range(size)) for i in range(size)
    ]
    return beta, [inverse[i][i] for i in range(size)]


def invert(matrix: list[list[float]]) -> list[list[float]]:
    """
    Invert a square matrix by Gauss-Jordan with partial pivoting.

    :param list[list[float]] matrix: The matrix.
    :returns: Its inverse.
    :rtype: list[list[float]]
    :raises ValueError: If the matrix is singular.
    """
    size = len(matrix)
    work = [
        list(row) + [1.0 if i == j else 0.0 for j in range(size)]
        for i, row in enumerate(matrix)
    ]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(work[r][col]))
        if abs(work[pivot][col]) < PIVOT_FLOOR:
            raise ValueError("the matrix is singular")
        work[col], work[pivot] = work[pivot], work[col]
        scale = work[col][col]
        work[col] = [v / scale for v in work[col]]
        for other in range(size):
            if other != col:
                factor = work[other][col]
                work[other] = [
                    v - factor * p
                    for v, p in zip(work[other], work[col], strict=True)
                ]
    return [row[size:] for row in work]
