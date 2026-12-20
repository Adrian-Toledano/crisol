"""A GpuSensor that replays scripted samples."""

from collections.abc import Sequence

from crisol.domain.tuning_runs import GpuReading


class FakeGpuSensor:
    """
    A `GpuSensor` that returns the samples given up front, in order.

    When the script runs out it keeps returning the last sample; an empty
    script behaves like a machine without a GPU. A `None` sample is one
    failed read. Used by tests and demos, so no GPU is needed.

    :ivar int reads: How many times `read` has been called.
    """

    def __init__(self, samples: Sequence[GpuReading | None]) -> None:
        """
        Build the fake.

        :param Sequence[GpuReading | None] samples: What successive reads
            return.
        :returns: Nothing.
        :rtype: None
        """
        self._samples = tuple(samples)
        self.reads = 0

    def read(self) -> GpuReading | None:
        """
        Return the next scripted sample.

        :returns: The sample for this read, the last one once the script is
            used up, or None when the script is empty.
        :rtype: GpuReading | None
        """
        if not self._samples:
            self.reads += 1
            return None
        position = min(self.reads, len(self._samples) - 1)
        self.reads += 1
        return self._samples[position]
