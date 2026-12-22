"""Run one planned run: apply, wait, warm up, measure, record.

`run_one` is the whole life of one run. It unloads the models (so the GPU
holds nothing of ours and the start state is honest), writes the settings
into the scratch preset, waits until the server has picked them up, waits
for the cooldown, sends the warmup requests (discarded), measures the real
ones, and appends the record to `runs.csv` and the readings to
`samples.csv`.

Spike S1: llama-swap reloads its config by polling every 2 s, and a request
sent right after a change can be served by the OLD process. The run
therefore waits on a `ReloadCheck` before the first request. Both known
checks are cheap; `available_check` only sees a NEW id, so a check that
reads the running server's settings (`/props`) is what makes a second
change of the same scratch id safe.

A run that fails keeps its reason, a run that starts dirty is not
measured; both are recorded and never raise. A run that fails because the
server was unreachable or answered 502, 503 or 504 (`ProviderUnavailable`)
is tried once more, after a short pause; only the result of the last
attempt is recorded, and a success after a retry says so in `error`. A
refusal of the request, a setting the server never picks up and a dirty
start are final: they are not retried. Only `KeyboardInterrupt`
passes through, so a block can stop on Ctrl-C.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from crisol.application.model_remove import RemoveTools
from crisol.application.tuning.checks import first_of, flag_values
from crisol.application.tuning.decode import decode_run
from crisol.application.tuning.kv_estimate import kv_bytes
from crisol.application.tuning.measure import (
    Clock,
    RequestMeasure,
    measure_request,
    summarize,
)
from crisol.application.tuning.samples import append_samples, samples_path
from crisol.application.tuning.scratch_preset import apply_setting
from crisol.application.tuning.start_state import Sleep, prepare_start
from crisol.application.tuning.store import append_run
from crisol.application.tuning.tools import TuneError
from crisol.domain.chat import ChatRequest, GenerationOptions, Message, Role
from crisol.domain.context_size import padded_context
from crisol.domain.errors import ProviderError, ProviderUnavailable
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_ids import ModelId
from crisol.domain.ports import GpuSensor, LLMProvider, ModelRuntime
from crisol.domain.sizes import MIB
from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import (
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)

CACHE_K_FLAGS = ("--cache-type-k", "-ctk")
CACHE_V_FLAGS = ("--cache-type-v", "-ctv")
DEFAULT_CACHE_TYPE = "f16"
RESERVE_MB = 512
RETRY_PAUSE_S = 5.0
RETRY_NOTE = "retried once after"
UNKNOWN_BUILD = "unknown"
SETTLE_POLL_S = 0.5
SETTLE_TIMEOUT_S = 5.0
SETTLE_TOLERANCE_MB = 16
ReloadCheck = Callable[[ModelId, RunSetting], bool]


@dataclass(frozen=True, slots=True)
class RunDeps:
    """
    Everything a run needs from outside.

    :ivar Experiment experiment: The experiment.
    :ivar RemoveTools edit: Writes the scratch preset.
    :ivar LLMProvider provider: Sends the requests.
    :ivar ModelRuntime runtime: Unloads models before the run.
    :ivar GpuSensor sensor: Read for the start state and while streaming.
    :ivar str prompt: The text of the measurement case.
    :ivar Path runs_path: The `runs.csv` file; `samples.csv` is beside it.
    :ivar ReloadCheck reloaded: True once the server runs the setting.
    :ivar Clock clock: A monotonic clock in seconds.
    :ivar Sleep sleep: Waits that many seconds.
    :ivar Callable[[], datetime] now: Wall time for `started_at`.
    :ivar int default_context: The registered context of the model, used
        for the KV estimate when the setting has none.
    :ivar GgufHeader | None header: The model's geometry; without it the
        computed responses are left out.
    :ivar float reload_timeout_s: How long to wait for `reloaded`.
    :ivar float reload_poll_s: Seconds between checks.
    """

    experiment: Experiment
    edit: RemoveTools
    provider: LLMProvider
    runtime: ModelRuntime
    sensor: GpuSensor
    prompt: str
    runs_path: Path
    reloaded: ReloadCheck
    clock: Clock
    sleep: Sleep
    now: Callable[[], datetime]
    default_context: int
    header: GgufHeader | None = None
    reload_timeout_s: float = 60.0
    reload_poll_s: float = 0.5


@dataclass(frozen=True, slots=True)
class Outcome:
    """
    What the body of a run produced.

    :ivar RunStatus status: OK or DIRTY.
    :ivar StartState start: The start state.
    :ivar tuple[tuple[str, float], ...] responses: The values.
    :ivar str server_build: The build id, or `"unknown"`.
    :ivar tuple[RequestMeasure, ...] measures: The measured requests, for
        the sample file.
    """

    status: RunStatus
    start: StartState
    responses: tuple[tuple[str, float], ...]
    server_build: str
    measures: tuple[RequestMeasure, ...]


def run_one(deps: RunDeps, planned: PlannedRun) -> RunRecord:
    """
    Run one planned run and record it.

    :param RunDeps deps: What the run needs.
    :param PlannedRun planned: The run.
    :returns: The record that was appended to `runs.csv`: OK, DIRTY or
        FAILED. A failure never raises.
    :rtype: RunRecord
    :raises RunStoreError: If the results folder belongs to another
        experiment.
    :raises OSError: If a results file cannot be written.
    """
    setting = setting_of(deps.experiment, planned)
    started_at = deps.now()
    began = deps.clock()
    outcome, error = attempt_with_retry(deps, setting)
    record = RunRecord(
        planned=planned,
        status=outcome.status,
        setting=setting,
        responses=outcome.responses,
        start=outcome.start,
        server_build=outcome.server_build,
        started_at=started_at,
        duration_s=max(deps.clock() - began, 0.0),
        error=error,
    )
    store_run(deps, record, outcome)
    return record


def attempt_with_retry(
    deps: RunDeps, setting: RunSetting
) -> tuple[Outcome, str]:
    """
    Do the run, once more when the server was briefly unavailable.

    :param RunDeps deps: What the run needs.
    :param RunSetting setting: The settings to apply.
    :returns: The outcome and the note for the `error` column: empty for
        a clean first attempt, the reason for a failure, or the retry
        note with the first reason when the second attempt worked.
    :rtype: tuple[Outcome, str]
    """
    try:
        return attempt(deps, setting), ""
    except ProviderUnavailable as first:
        return retry_once(deps, setting, reason_of(first))
    except (TuneError, ProviderError) as failure:
        return failed_outcome(), reason_of(failure)


def retry_once(
    deps: RunDeps, setting: RunSetting, first_reason: str
) -> tuple[Outcome, str]:
    """
    Do the run a second and last time.

    :param RunDeps deps: What the run needs.
    :param RunSetting setting: The settings to apply.
    :param str first_reason: Why the first attempt failed.
    :returns: The outcome and the note: the retry note when it worked, the
        reason of both failures when it did not. Nothing of the first
        attempt is kept.
    :rtype: tuple[Outcome, str]
    """
    deps.sleep(RETRY_PAUSE_S)
    try:
        return attempt(deps, setting), f"{RETRY_NOTE}: {first_reason}"
    except (TuneError, ProviderError) as failure:
        reason = f"{reason_of(failure)} (after a retry; first: {first_reason})"
        return failed_outcome(), reason


def reason_of(failure: Exception) -> str:
    """
    Write why a run failed.

    :param Exception failure: The error.
    :returns: Its message, or its class name when it has none.
    :rtype: str
    """
    return str(failure) or type(failure).__name__


def setting_of(experiment: Experiment, planned: PlannedRun) -> RunSetting:
    """
    Decide the settings of a planned run.

    :param Experiment experiment: The experiment.
    :param PlannedRun planned: The run.
    :returns: The baseline for a baseline run (the experiment's own, or
        the model's current settings when none is given), the decoded
        corner or center otherwise.
    :rtype: RunSetting
    """
    if planned.kind is RunKind.BASELINE:
        return experiment.baseline or RunSetting(())
    return decode_run(experiment, planned.coded)


def failed_outcome() -> Outcome:
    """
    Build the outcome of a run that could not be measured.

    :returns: A FAILED outcome with no responses and an unknown start.
    :rtype: Outcome
    """
    return Outcome(
        RunStatus.FAILED,
        StartState(None, None, None, False),
        (),
        UNKNOWN_BUILD,
        (),
    )


def attempt(deps: RunDeps, setting: RunSetting) -> Outcome:
    """
    Do the steps of a run.

    :param RunDeps deps: What the run needs.
    :param RunSetting setting: The settings to apply.
    :returns: The outcome; DIRTY (nothing measured) when the start broke
        the limits.
    :rtype: Outcome
    :raises TuneError: If the preset cannot be written or the server does
        not pick it up in time.
    :raises ProviderError: If a request fails.
    """
    deps.runtime.unload_all()
    foreign_mb = foreign_baseline(deps)
    scratch = apply_setting(deps.edit, deps.experiment.model, setting)
    wait_for_reload(deps, scratch, setting)
    start = prepare_start(
        deps.sensor,
        deps.experiment.measurement,
        deps.clock,
        deps.sleep,
        foreign_mb,
    )
    if start.dirty:
        return Outcome(RunStatus.DIRTY, start, (), UNKNOWN_BUILD, ())
    return measured_outcome(deps, scratch, setting, start)


def foreign_baseline(deps: RunDeps) -> int | None:
    """
    Read the GPU memory in use while none of our models is loaded.

    The driver can take a moment to free the memory of the model that was
    just unloaded, so the sensor is read again until the value stops
    falling (a fall of no more than 16 MiB) or 5 s pass.

    :param RunDeps deps: Holds the sensor, the clock and the sleep.
    :returns: MiB in use, all of it foreign; None without a first reading.
    :rtype: int | None
    """
    first = deps.sensor.read()
    if first is None:
        return None
    used = first.mem_used_mb
    started = deps.clock()
    while deps.clock() - started < SETTLE_TIMEOUT_S:
        deps.sleep(SETTLE_POLL_S)
        latest = deps.sensor.read()
        if latest is None:
            break
        fall = used - latest.mem_used_mb
        used = min(used, latest.mem_used_mb)
        if fall <= SETTLE_TOLERANCE_MB:
            break
    return used


def wait_for_reload(
    deps: RunDeps, scratch: ModelId, setting: RunSetting
) -> None:
    """
    Wait until the server runs the new setting, with a timeout.

    :param RunDeps deps: Holds the check, the timeout and the poll time.
    :param ModelId scratch: The scratch id.
    :param RunSetting setting: The setting that must be in force.
    :returns: Nothing.
    :rtype: None
    :raises TuneError: If the check is still false at the timeout.
    """
    waited = 0.0
    while not deps.reloaded(scratch, setting):
        if waited >= deps.reload_timeout_s:
            raise TuneError(
                f"the server did not pick up the settings of {scratch} "
                f"within {deps.reload_timeout_s:g} s"
            )
        deps.sleep(deps.reload_poll_s)
        waited += deps.reload_poll_s


def measured_outcome(
    deps: RunDeps, scratch: ModelId, setting: RunSetting, start: StartState
) -> Outcome:
    """
    Warm up, measure and summarize.

    :param RunDeps deps: What the run needs.
    :param ModelId scratch: The scratch id to request.
    :param RunSetting setting: The settings in force.
    :param StartState start: The start state of the run.
    :returns: An OK outcome.
    :rtype: Outcome
    :raises ProviderError: If a request fails.
    """
    rules = deps.experiment.measurement
    request = build_request(deps, scratch)
    warmups = [send(deps, request) for _ in range(rules.warmup_requests)]
    measures = tuple(send(deps, request) for _ in range(rules.requests))
    values = dict(summarize(measures, deps.experiment.responses))
    values.update(computed_values(deps, setting, warmups, measures))
    responses = tuple(
        (name, values[name])
        for name in deps.experiment.responses
        if name in values
    )
    builds = [m.server_build for m in measures if m.server_build]
    return Outcome(
        RunStatus.OK,
        start,
        responses,
        builds[0] if builds else UNKNOWN_BUILD,
        measures,
    )


def build_request(deps: RunDeps, scratch: ModelId) -> ChatRequest:
    """
    Build the measurement request.

    The prompt cache is off so every request does the whole prompt, and
    sampling is fixed so the reply length does not drift.

    :param RunDeps deps: Holds the prompt and the measurement rules.
    :param ModelId scratch: The model id to request.
    :returns: The request.
    :rtype: ChatRequest
    """
    options = GenerationOptions(
        temperature=0.0,
        max_tokens=deps.experiment.measurement.max_tokens,
        seed=deps.experiment.seed,
    )
    return ChatRequest(
        str(scratch),
        (Message(Role.USER, deps.prompt),),
        options,
        cache_prompt=False,
    )


def send(deps: RunDeps, request: ChatRequest) -> RequestMeasure:
    """
    Send one request with the sensor sampled between chunks.

    :param RunDeps deps: Holds the provider, sensor and sample period.
    :param ChatRequest request: The request.
    :returns: The measure.
    :rtype: RequestMeasure
    :raises ProviderError: If the request fails.
    """
    every = deps.experiment.measurement.sample_every_s
    return measure_request(
        deps.provider, deps.sensor, request, every, deps.clock
    )


def computed_values(
    deps: RunDeps,
    setting: RunSetting,
    warmups: list[RequestMeasure],
    measures: tuple[RequestMeasure, ...],
) -> dict[str, float]:
    """
    Compute the responses that are not read from the request or sensor.

    Needs the GGUF header for the two KV responses and a warmup for
    `load_s`; whatever cannot be known is left out.

    :param RunDeps deps: Holds the header and the context default.
    :param RunSetting setting: The settings in force.
    :param list[RequestMeasure] warmups: The discarded warmup requests.
    :param tuple[RequestMeasure, ...] measures: The measured requests.
    :returns: The computed values that apply.
    :rtype: dict[str, float]
    """
    wanted = deps.experiment.responses
    found: dict[str, float] = {}
    first = warmups[0].first_text_s if warmups else None
    if "load_s" in wanted and first is not None:
        found["load_s"] = first
    if deps.header is None:
        return found
    kv_mb = kv_estimate_mb(deps, setting)
    if "kv_cache_est_mb" in wanted and kv_mb is not None:
        found["kv_cache_est_mb"] = kv_mb
    return found | extra_context(deps, setting, measures)


def cache_types(setting: RunSetting) -> tuple[str, str]:
    """
    Read the K and V cache types a setting asks for.

    :param RunSetting setting: The settings.
    :returns: (K type, V type); `f16` for one that is not set.
    :rtype: tuple[str, str]
    """
    flags = flag_values(setting)
    k_type = first_of(flags, CACHE_K_FLAGS) or DEFAULT_CACHE_TYPE
    v_type = first_of(flags, CACHE_V_FLAGS) or DEFAULT_CACHE_TYPE
    return k_type, v_type


def kv_estimate_mb(deps: RunDeps, setting: RunSetting) -> float | None:
    """
    Estimate the KV cache of a setting in MiB.

    :param RunDeps deps: Holds the header and the context default.
    :param RunSetting setting: The settings in force.
    :returns: MiB, or None without a header or for an unknown type.
    :rtype: float | None
    """
    if deps.header is None:
        return None
    k_type, v_type = cache_types(setting)
    context = padded_context(setting.context_length or deps.default_context)
    try:
        return kv_bytes(deps.header, k_type, v_type, context) / MIB
    except ValueError:
        return None


def extra_context(
    deps: RunDeps, setting: RunSetting, measures: tuple[RequestMeasure, ...]
) -> dict[str, float]:
    """
    Count the extra context tokens that still fit, when it is wanted.

    :param RunDeps deps: Holds the header.
    :param RunSetting setting: The settings in force.
    :param tuple[RequestMeasure, ...] measures: The measured requests;
        the free memory is the one at their peak use.
    :returns: `extra_ctx_tokens`, or nothing when it is not wanted or
        cannot be known.
    :rtype: dict[str, float]
    """
    free = dict(summarize(measures, ("vram_free_mb",))).get("vram_free_mb")
    if "extra_ctx_tokens" not in deps.experiment.responses or free is None:
        return {}
    if deps.header is None:
        return {}
    k_type, v_type = cache_types(setting)
    try:
        per_token = kv_bytes(deps.header, k_type, v_type, 1)
    except ValueError:
        return {}
    usable = max(free - RESERVE_MB, 0.0) * MIB
    return {"extra_ctx_tokens": float(int(usable // per_token))}


def store_run(deps: RunDeps, record: RunRecord, outcome: Outcome) -> None:
    """
    Append the run and its readings to the results folder.

    :param RunDeps deps: Holds the paths and the experiment.
    :param RunRecord record: The run.
    :param Outcome outcome: Holds the readings.
    :returns: Nothing.
    :rtype: None
    :raises RunStoreError: If the folder belongs to another experiment.
    :raises OSError: If a file cannot be written.
    """
    readings = tuple(s for m in outcome.measures for s in m.samples)
    if readings:
        append_samples(
            samples_path(deps.runs_path),
            deps.experiment,
            record.planned.order,
            readings,
        )
    append_run(deps.runs_path, deps.experiment, record)
