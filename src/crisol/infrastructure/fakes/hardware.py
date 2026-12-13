"""A HardwareDetector that returns a profile given up front."""

from crisol.domain.hardware import HardwareProfile


class FakeHardware:
    """
    A `HardwareDetector` that always reports the same profile.

    Used by tests and by `--provider fake` demos, so no GPU is needed.
    """

    def __init__(self, profile: HardwareProfile) -> None:
        """
        Build the fake.

        :param HardwareProfile profile: What detect() returns.
        :returns: Nothing.
        :rtype: None
        """
        self._profile = profile

    def detect(self) -> HardwareProfile:
        """
        Report the configured profile.

        :returns: The profile given at construction.
        :rtype: HardwareProfile
        """
        return self._profile
