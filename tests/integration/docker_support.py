"""The docker call shared by the live tests.

The file is ordered functions only.
"""

import subprocess


def docker(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    """
    Run the docker CLI and capture its text output.

    :param str args: The arguments after `docker`.
    :param int timeout: Seconds before the call is abandoned.
    :returns: The finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    return subprocess.run(
        ("docker", *args),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
