"""Tests for `model apply` and the out-of-date check of `model list`.

The file work is replaced by in-memory functions; the real files are
covered by the CLI tests.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from crisol.application.llama_swap_config import generate_llama_swap_config
from crisol.application.model_apply import (
    ApplyReport,
    ApplyTools,
    ConfigState,
    config_state,
    render_apply_report,
    render_config_state,
    run_apply,
    unload_question,
)
from crisol.application.model_edit import (
    ConfigWrite,
    EditTools,
    ModelEditError,
)
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.hardware import Backend
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings

BASE_ID = "qwen3-8b-q4_k_m"
SHARED = SharedSettings(base="llama-server --port ${PORT}")
SPECS = (
    ModelSpec(
        alias=BASE_ID,
        runtime_id=BASE_ID,
        roles=frozenset({ModelRole.CHAT}),
        context_length=16384,
        file="a.gguf",
    ),
)
GENERATED = generate_llama_swap_config(SPECS, SHARED)
CONFIG_FILE = Path("run/llama-swap.yaml")


@dataclass
class Rig:
    """
    The pretend files and the record of what happened.

    :ivar str | None config: The llama-swap config on disk; None when the
        file is missing.
    :ivar tuple[str, ...] running: The ids llama-swap has loaded.
    :ivar bool reachable: False makes the runtime raise.
    :ivar bool answer: What the user answers to a question.
    :ivar bool validated: What the config writer reports.
    :ivar Backend backend: The backend the edit tools carry.
    :ivar list[str] questions: The questions asked.
    :ivar list[str] events: The writes and runtime calls, in order.
    """

    config: str | None = "old: config\n"
    running: tuple[str, ...] = ()
    reachable: bool = True
    answer: bool = True
    validated: bool = True
    backend: Backend = "cuda"
    questions: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)

    def tools(self) -> ApplyTools:
        """
        Build the tools over this rig.

        :returns: The tools. `write_models` fails: apply never edits the
            registry.
        :rtype: ApplyTools
        """

        def write_config(text: str) -> ConfigWrite:
            self.events.append("write")
            self.config = text
            return ConfigWrite(True, self.validated)

        def write_models(_text: str) -> None:
            raise AssertionError("apply must not write models.yaml")

        def running_ids() -> list[str]:
            self.events.append("ask")
            if not self.reachable:
                raise ProviderUnavailable("llama-swap is down")
            return list(self.running)

        edit = EditTools(
            read_text=lambda: "TEXT",
            parse=lambda _text: (SPECS, SHARED),
            splice=lambda text, _spec: text,
            write_config=write_config,
            write_models=write_models,
            backend=self.backend,
        )
        return ApplyTools(edit, lambda: self.config, running_ids)

    def confirm(self, question: str) -> bool:
        """
        Answer a question as the user would.

        :param str question: The question.
        :returns: `answer`.
        :rtype: bool
        """
        self.questions.append(question)
        return self.answer


def apply(rig: Rig, assume_yes: bool = False) -> ApplyReport:
    """
    Run `apply` over a rig.

    :param Rig rig: The pretend files.
    :param bool assume_yes: True for `--yes`.
    :returns: The report.
    :rtype: ApplyReport
    """
    return run_apply(rig.tools(), rig.confirm, assume_yes)


def test_an_up_to_date_config_is_not_written_or_asked_about() -> None:
    """
    The same text on disk means nothing to do, even with a model loaded.

    :returns: None; a pass means no write, no runtime call, no question and
        a report that nothing was written.
    :rtype: None
    """
    rig = Rig(config=GENERATED, running=(BASE_ID,))
    report = apply(rig)
    assert report.config == ConfigWrite(False, False)
    assert (rig.events, rig.questions) == ([], [])


def test_a_changed_config_with_nothing_running_is_written_unasked() -> None:
    """
    With no model loaded there is nothing to unload, so no question.

    :returns: None; a pass means the generated text was written after
        asking the runtime, and nobody was asked.
    :rtype: None
    """
    rig = Rig()
    report = apply(rig)
    assert rig.config == GENERATED
    assert report.config.written is True
    assert rig.events == ["ask", "write"]
    assert rig.questions == []


def test_a_missing_config_file_is_written() -> None:
    """
    No file yet counts as a change.

    :returns: None; a pass means the generated text was written.
    :rtype: None
    """
    rig = Rig(config=None)
    apply(rig)
    assert rig.config == GENERATED


def test_a_running_model_is_named_in_the_question() -> None:
    """
    The user is told which model the write unloads, and may agree.

    :returns: None; a pass means one question with the id and "unloads",
        asked before the write, and the config written after yes.
    :rtype: None
    """
    rig = Rig(running=(BASE_ID,), answer=True)
    apply(rig)
    assert len(rig.questions) == 1
    assert BASE_ID in rig.questions[0]
    assert "unloads" in rig.questions[0]
    assert rig.events == ["ask", "write"]
    assert rig.config == GENERATED


def test_declining_writes_nothing() -> None:
    """
    A "no" is an error and leaves the config as it was.

    :returns: None; a pass means ModelEditError, no write and the old
        text still there.
    :rtype: None
    """
    rig = Rig(running=(BASE_ID,), answer=False)
    with pytest.raises(ModelEditError, match="nothing was written"):
        apply(rig)
    assert rig.events == ["ask"]
    assert rig.config == "old: config\n"


def test_yes_skips_the_question_and_the_runtime() -> None:
    """
    `--yes` writes without asking and without calling llama-swap.

    :returns: None; a pass means a write, no question and no runtime call.
    :rtype: None
    """
    rig = Rig(running=(BASE_ID,), answer=False)
    apply(rig, assume_yes=True)
    assert rig.events == ["write"]
    assert rig.questions == []


def test_an_unreachable_runtime_asks_in_other_words() -> None:
    """
    When llama-swap cannot be asked, the user decides without knowing.

    :returns: None; a pass means the question says it could not check, and
        yes writes the config.
    :rtype: None
    """
    rig = Rig(reachable=False, answer=True)
    apply(rig)
    assert len(rig.questions) == 1
    assert "could not check" in rig.questions[0]
    assert rig.config == GENERATED


def test_an_unreachable_runtime_and_a_no_writes_nothing() -> None:
    """
    Declining the unknown-state question stops before the write.

    :returns: None; a pass means ModelEditError and the old text.
    :rtype: None
    """
    rig = Rig(reachable=False, answer=False)
    with pytest.raises(ModelEditError, match="nothing was written"):
        apply(rig)
    assert rig.config == "old: config\n"


def test_yes_also_skips_the_unreachable_question() -> None:
    """
    `--yes` covers the case where llama-swap cannot be asked.

    :returns: None; a pass means the config was written, nobody asked.
    :rtype: None
    """
    rig = Rig(reachable=False, answer=False)
    apply(rig, assume_yes=True)
    assert rig.questions == []
    assert rig.config == GENERATED


def test_a_registry_without_a_launch_macro_cannot_be_applied() -> None:
    """
    A missing `shared.base` is an edit error and nothing is written.

    :returns: None; a pass means ModelEditError naming `shared.base`, and
        no write, no runtime call, no question.
    :rtype: None
    """
    rig = Rig()
    tools = rig.tools()
    bare = replace(tools.edit, parse=lambda _t: (SPECS, SharedSettings()))
    with pytest.raises(ModelEditError, match=r"shared\.base"):
        run_apply(replace(tools, edit=bare), rig.confirm, False)
    assert (rig.events, rig.questions) == ([], [])


def test_a_rejected_config_is_an_error_and_writes_nothing() -> None:
    """
    The writer's refusal escapes untouched.

    :returns: None; a pass means the same ModelEditError.
    :rtype: None
    """
    rig = Rig()
    tools = rig.tools()

    def reject(_text: str) -> ConfigWrite:
        raise ModelEditError("llama-swap rejected the generated config")

    broken = replace(tools.edit, write_config=reject)
    with pytest.raises(ModelEditError, match="rejected"):
        run_apply(replace(tools, edit=broken), rig.confirm, True)
    assert rig.config == "old: config\n"


def test_the_report_says_validated_unvalidated_or_up_to_date() -> None:
    """
    Each outcome has its own wording; written ones say it reloads itself.

    :returns: None; a pass means the three outcomes differ as expected,
        the written ones say llama-swap reloads within about 2 seconds
        and unloads the running model, and every outcome carries the
        one-time `crisol ui start` note.
    :rtype: None
    """

    def text(config: ConfigWrite) -> str:
        return render_apply_report(ApplyReport(config), CONFIG_FILE)

    checked = text(ConfigWrite(True, True))
    unchecked = text(ConfigWrite(True, False))
    same = text(ConfigWrite(False, False))
    assert "wrote run/llama-swap.yaml (validated with llama-swap)" in checked
    assert "NOT validated" in unchecked
    for written in (checked, unchecked):
        assert "reloads it within about 2 seconds" in written
        assert "unloads the running model" in written
        assert "force-recreate" not in written
    for report in (checked, unchecked, same):
        assert report.count("crisol ui start") == 1
        assert "started before this change" in report
    first, second = same.split("\n", 1)
    assert first == "run/llama-swap.yaml is already up to date"
    assert "reloads it within" not in second


def test_config_state_compares_the_generated_text_with_the_file() -> None:
    """
    Equal text is up to date, other text is out of date, no file is missing.

    :returns: None; a pass means the three states, with no runtime call.
    :rtype: None
    """
    for config, expected in (
        (GENERATED, ConfigState.UP_TO_DATE),
        ("old: config\n", ConfigState.OUT_OF_DATE),
        (None, ConfigState.MISSING),
    ):
        rig = Rig(config=config)
        assert config_state(rig.tools()) is expected
        assert rig.events == []


def test_the_config_state_has_a_line_only_when_something_is_wrong() -> None:
    """
    No line for an up-to-date config; the others say what to run.

    :returns: None; a pass means None, then the out-of-date line, then a
        line saying the file is missing and what to run.
    :rtype: None
    """
    assert render_config_state(ConfigState.UP_TO_DATE, CONFIG_FILE) is None
    assert render_config_state(ConfigState.OUT_OF_DATE, CONFIG_FILE) == (
        "llama-swap config is out of date: run 'crisol model apply'"
    )
    missing = render_config_state(ConfigState.MISSING, CONFIG_FILE)
    assert missing is not None
    assert "run/llama-swap.yaml is missing" in missing
    assert "crisol model apply" in missing


def test_the_question_names_every_running_model() -> None:
    """
    With two models loaded, the question lists both, in order.

    :returns: None; a pass means both ids are in the question, comma
        separated, and an empty runtime gives no question.
    :rtype: None
    """
    question = unload_question(lambda: ["model-a", "model-b"])
    assert question == "this unloads model-a, model-b; continue?"
    assert unload_question(list) is None


def test_the_report_records_what_was_loaded_when_it_asked() -> None:
    """
    The report carries the ids found loaded; `--yes` never asks.

    :returns: None; a pass means a loaded id is kept, nothing loaded is an
        empty tuple, and `--yes` leaves it unknown (None).
    :rtype: None
    """
    assert apply(Rig(running=(BASE_ID,), answer=True)).loaded == (BASE_ID,)
    assert apply(Rig()).loaded == ()
    assert apply(Rig(running=(BASE_ID,)), assume_yes=True).loaded is None


def test_the_unload_sentence_only_appears_when_a_model_was_loaded() -> None:
    """
    No sentence about unloading when nothing was loaded.

    :returns: None; a pass means "unloads" is absent for an empty loaded
        tuple and present for a loaded one or an unknown one.
    :rtype: None
    """
    written = ConfigWrite(True, True)

    def text(loaded: tuple[str, ...] | None) -> str:
        report = ApplyReport(written, loaded)
        return render_apply_report(report, CONFIG_FILE)

    assert "reloads it within about 2 seconds" in text(())
    assert "unloads" not in text(())
    assert "this unloads the running model" in text((BASE_ID,))
    assert "this unloads the running model" in text(None)


def test_an_unreachable_runtime_is_not_recorded_as_loaded() -> None:
    """
    When the runtime cannot be asked, the report does not claim a count.

    :returns: None; a pass means `loaded` is None after the user confirms,
        and the text still warns that the running model is unloaded.
    :rtype: None
    """
    rig = Rig(reachable=False, answer=True)
    report = apply(rig)
    assert report.loaded is None
    text = render_apply_report(report, CONFIG_FILE)
    assert "this unloads the running model" in text


def test_apply_writes_cpu_flags_when_the_backend_is_cpu() -> None:
    """
    The backend of the edit tools reaches the generated config.

    :returns: None; a pass means the cpu text has `--n-gpu-layers 0` and
        the cuda text has none.
    :rtype: None
    """
    cuda_rig = Rig()
    cpu_rig = Rig(backend="cpu")
    apply(cuda_rig)
    apply(cpu_rig)
    assert "--n-gpu-layers" not in str(cuda_rig.config)
    assert "--n-gpu-layers 0" in str(cpu_rig.config)
