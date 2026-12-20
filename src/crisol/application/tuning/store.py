"""The run store: `runs.csv`, one row per measured run.

The header is derived from the experiment and is the schema, as in
ADR-0032: the fixed columns, then one `factor_<name>` column per factor
(its coded value) and one `response_<name>` column per response. The first
column is the experiment hash. There is no migration: a file written for
another experiment is refused, never rewritten.

The file is ordered constants, classes, then functions.
"""

from crisol.domain.tuning import Experiment

HASH_COLUMN = "experiment_hash"
PLAN_COLUMNS = ("order", "block", "std_order", "kind", "replicate")
SETTING_COLUMNS = ("status", "flags", "context_length")
RESULT_COLUMNS = (
    "gpu_temp_c",
    "throttled",
    "foreign_gpu_mb",
    "dirty",
    "server_build",
    "started_at",
    "duration_s",
    "error",
)
FACTOR_PREFIX = "factor_"
RESPONSE_PREFIX = "response_"


def run_columns(experiment: Experiment) -> tuple[str, ...]:
    """
    Name the columns of `runs.csv` for this experiment, in file order.

    :param Experiment experiment: The experiment.
    :returns: The experiment hash, the plan columns, one coded column per
        factor, the status and setting columns, then one column per
        response and the remaining result columns.
    :rtype: tuple[str, ...]
    """
    factors = tuple(FACTOR_PREFIX + name for name in experiment.factor_names)
    responses = tuple(RESPONSE_PREFIX + name for name in experiment.responses)
    return (
        HASH_COLUMN,
        *PLAN_COLUMNS,
        *factors,
        *SETTING_COLUMNS,
        *responses,
        *RESULT_COLUMNS,
    )
