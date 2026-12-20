"""Resource probes: memory of a child command and GPU memory.

Every reader is injected, so no unit test starts a process, reads a real
GPU or waits.
"""

import resource
from collections.abc import Callable

KIB_PER_MIB = 1024


def peak_child_rss_mb(
    run_child: Callable[[], object],
    read_children_peak_kb: Callable[[], int],
) -> float:
    """
    Run a child command, then read the peak resident memory of children.

    The kernel keeps the largest peak of all waited children, so run the
    child in a fresh process when the number must belong to it alone.

    :param Callable[[], object] run_child: Starts the child and waits for
        it to end.
    :param Callable[[], int] read_children_peak_kb: Returns the peak
        resident memory of waited children in KiB.
    :returns: The peak in MiB.
    :rtype: float
    """
    run_child()
    return read_children_peak_kb() / KIB_PER_MIB


def children_peak_kb() -> int:
    """
    Read the peak resident memory of waited children from the kernel.

    :returns: The peak in KiB (Linux reports `ru_maxrss` in KiB).
    :rtype: int
    """
    return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
