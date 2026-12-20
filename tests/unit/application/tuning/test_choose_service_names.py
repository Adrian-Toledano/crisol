"""Tests that the choose report names the factors and the responses.

The file is ordered tests only.
"""

from pathlib import Path

from crisol.application.tuning.design import build_design
from tests.unit.application.tuning.store_support import make_experiment
from tests.unit.application.tuning.test_choose_service import (
    LIMITED,
    choose_of,
)


def test_the_report_names_the_factors_in_coded_order(
    tmp_path: Path,
) -> None:
    """
    Carry the factor names so a coded point can be printed with names.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the names equal the design's.
    :rtype: None
    """
    experiment = make_experiment(objective=LIMITED)
    report = choose_of(tmp_path, experiment)
    assert report.factor_names == build_design(experiment).factor_names


def test_the_report_names_every_expected_response(tmp_path: Path) -> None:
    """
    Carry the responses the experiment asked for, measured or not.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a response nobody measured is listed.
    :rtype: None
    """
    experiment = make_experiment(
        objective=LIMITED,
        responses=("gen_tps", "vram_used_mb", "power_w"),
    )
    report = choose_of(tmp_path, experiment)
    assert report.responses == ("gen_tps", "vram_used_mb", "power_w")
