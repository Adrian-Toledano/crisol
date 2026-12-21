"""
Two small helpers shared by the bench and eval runners.

The file is ordered functions only.
"""

from datetime import UTC, datetime

from crisol.domain.ports import ModelRuntime


def utc_now() -> datetime:
    """
    Return the current time in UTC.

    :returns: The time, with a UTC offset.
    :rtype: datetime
    """
    return datetime.now(UTC)


def release_after(runtime: ModelRuntime, error: BaseException) -> None:
    """
    Release the GPU while `error` propagates, without masking it.

    :param ModelRuntime runtime: The runtime to unload.
    :param BaseException error: The error of the run. If the release
        fails too, that failure is added to it as a note.
    :returns: Nothing.
    :rtype: None
    """
    try:
        runtime.unload_all()
    except Exception as unload_error:
        error.add_note(f"unload_all also failed: {unload_error}")
