"""The runner flags for the CPU backend (ADR-0039).

Pure text work on the launch flags: no I/O. With `backend: cpu` no layer is
offloaded, flash attention is left at the server default, the KV cache is not
quantized (a CUDA assumption) and the thread count is explicit.

The file is ordered constants, then functions.
"""

import shlex

QUOTE_TRIGGERS = (" ", "\t", "\n", "'", '"')
LAYERS_FLAGS = ("--n-gpu-layers", "-ngl")
DROPPED_FLAGS = ("--flash-attn", "--cache-type-k", "--cache-type-v")
SHORT_GPU_FLAGS = ("-fa", "-ctk", "-ctv")
GPU_ONLY_FLAGS = DROPPED_FLAGS + SHORT_GPU_FLAGS
THREADS_FLAG = "--threads"
THREADS_FLAGS = (THREADS_FLAG, "-t")
DEFAULT_THREADS = 6
NOT_A_VALUE = ("-", "${")


def cpu_base(base: str) -> str:
    """
    Rewrite the shared base macro for the CPU.

    :param str base: The CUDA base text (one or more lines).
    :returns: The text on one line with `--n-gpu-layers 0`, no GPU-only
        flag, and a threads flag (kept in any spelling, or `--threads`
        added with the default). `-ngl` counts as the layers flag. A
        quoted value stays one word.
    :rtype: str
    :raises ValueError: If a quote is not closed.
    """
    words = cpu_words(shlex.split(base))
    if not any(is_layers_flag(word) for word in words):
        words.extend(("--n-gpu-layers", "0"))
    if not any(is_threads_flag(word) for word in words):
        words.extend((THREADS_FLAG, str(DEFAULT_THREADS)))
    return join_words(words)


def cpu_line(line: str) -> str:
    """
    Rewrite one model or preset flag line for the CPU.

    :param str line: A flag line such as `--flash-attn on --jinja`.
    :returns: The line without GPU-only flags and with layer counts at 0.
    :rtype: str
    :raises ValueError: If a quote is not closed.
    """
    return join_words(cpu_words(shlex.split(line)))


def cpu_words(words: list[str]) -> list[str]:
    """
    Drop the GPU-only flags (with their values) and zero the layer count.

    :param list[str] words: The words of a command.
    :returns: The rewritten words.
    :rtype: list[str]
    """
    kept: list[str] = []
    previous = ""
    skipping = False
    for word in words:
        # A dropped flag takes the next plain word as its value; a flag or
        # a `${...}` placeholder after it is not a value and stays.
        if skipping and not word.startswith(NOT_A_VALUE):
            skipping = False
            continue
        if is_gpu_only(word):
            skipping = "=" not in word
            continue
        skipping = False
        kept.append(zeroed(word, previous))
        previous = word
    return kept


def zeroed(word: str, previous: str) -> str:
    """
    Set a layer count to 0, in the spaced or the `flag=value` spelling.

    :param str word: One word of a command.
    :param str previous: The word before it.
    :returns: `0` for the value of a layers flag, `-ngl=0` for `-ngl=99`,
        else the word unchanged.
    :rtype: str
    """
    if previous in LAYERS_FLAGS:
        return "0"
    flag, separator, _ = word.partition("=")
    if separator and flag in LAYERS_FLAGS:
        return f"{flag}=0"
    return word


def split_flag_line(line: str) -> tuple[str, str]:
    """
    Split a flag line into its name and value, in either spelling.

    :param str line: A line such as `--ubatch-size 64` or `-ub=64`.
    :returns: (name, value); the name is empty for a blank line and the
        value is empty for a flag without one. The value is everything
        after the first whitespace character or `=`.
    :rtype: tuple[str, str]
    """
    words = line.split(maxsplit=1)
    first, rest = words[0] if words else "", words[1] if words[1:] else ""
    name, equals, attached = first.partition("=")
    if equals:
        return name, f"{attached} {rest}".strip()
    return name, rest.strip()


def is_layers_flag(word: str) -> bool:
    """
    Tell whether a word is the layers flag, in either spelling.

    :param str word: One word of a command.
    :returns: True for `--n-gpu-layers`, `-ngl` and `-ngl=99`.
    :rtype: bool
    """
    return word.split("=", 1)[0] in LAYERS_FLAGS


def is_threads_flag(word: str) -> bool:
    """
    Tell whether a word is the threads flag, in either spelling.

    :param str word: One word of a command.
    :returns: True for `--threads`, `-t`, `--threads=6` and `-t=6`.
    :rtype: bool
    """
    return word.split("=", 1)[0] in THREADS_FLAGS


def is_gpu_only(word: str) -> bool:
    """
    Tell whether a word is a GPU-only flag, in either spelling.

    :param str word: One word of a command.
    :returns: True for `--flash-attn`, `-fa=on` and the like.
    :rtype: bool
    """
    return word.split("=", 1)[0] in GPU_ONLY_FLAGS


def join_words(words: list[str]) -> str:
    """
    Join words into one line, quoting only a word that needs it.

    Placeholders such as `${PORT}` stay bare for llama-swap to expand.

    :param list[str] words: The words.
    :returns: The line.
    :rtype: str
    """
    return " ".join(quoted(word) for word in words)


def quoted(word: str) -> str:
    """
    Quote a word that holds a space or a quote.

    :param str word: One word.
    :returns: The word, shell-quoted when it needs it, else unchanged.
    :rtype: str
    """
    if any(char in word for char in QUOTE_TRIGGERS) or not word:
        return shlex.quote(word)
    return word
