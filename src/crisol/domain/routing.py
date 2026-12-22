"""Routing entities: the rules that choose a model for a request, the
policy that groups them, and the decision they produce (Phase 12,
ADR-0038).

These are plain frozen values. They hold only validation; the function
that applies them lives in the application layer.
"""

from dataclasses import dataclass

AUTO = "auto"


@dataclass(frozen=True, slots=True)
class RouteRule:
    """
    One rule: when its conditions hold, use a model.

    :ivar int | None prompt_chars_over: Match when the whole request (all
        messages) has more characters than this.
    :ivar int | None prompt_chars_under: Match when the whole request (all
        messages) has fewer characters than this.
    :ivar bool | None code_fence: Match when the last user message has (True)
        or lacks (False) a code fence; ``None`` ignores it.
    :ivar str use: Alias of the model to pick.
    :ivar bool hard: Whether the rule overrides the loaded model in
        sticky mode.
    :ivar tuple[str, ...] | None prompt_contains: Match when the last user
        message contains any of these phrases, ignoring case, as a plain
        substring (no word boundary, no pattern). At least one phrase and
        none blank; ``None`` ignores it.
    :ivar bool | None has_tools: Match when the request carries tools
        (True) or carries none (False); ``None`` ignores it.
    """

    prompt_chars_over: int | None
    prompt_chars_under: int | None
    code_fence: bool | None
    use: str
    hard: bool = False
    prompt_contains: tuple[str, ...] | None = None
    has_tools: bool | None = None

    def __post_init__(self) -> None:
        """
        Validate the rule.

        :raises ValueError: If no condition is set, a threshold is not
            positive, the two thresholds cannot both hold, or ``use`` is
            blank or ``auto``.
        """
        thresholds = (
            ("prompt_chars_over", self.prompt_chars_over),
            ("prompt_chars_under", self.prompt_chars_under),
        )
        for name, value in thresholds:
            if value is not None and value <= 0:
                raise ValueError(f"{name} must be positive")
        conditions = (
            self.prompt_chars_over,
            self.prompt_chars_under,
            self.code_fence,
            self.prompt_contains,
            self.has_tools,
        )
        if all(value is None for value in conditions):
            raise ValueError("a rule must set at least one condition")
        self._check_range()
        self._check_phrases()
        check_alias("use", self.use)

    def _check_range(self) -> None:
        """
        Reject thresholds that leave no prompt length to match.

        :raises ValueError: If both thresholds are set and
            ``prompt_chars_over`` is not below ``prompt_chars_under``.
        """
        over = self.prompt_chars_over
        under = self.prompt_chars_under
        if over is not None and under is not None and over >= under:
            raise ValueError(
                f"prompt_chars_over ({over}) must be below "
                f"prompt_chars_under ({under})"
            )

    def _check_phrases(self) -> None:
        """
        Reject an empty phrase list or a blank phrase.

        :raises ValueError: If ``prompt_contains`` is set and is empty or
            holds a blank phrase.
        """
        phrases = self.prompt_contains
        if phrases is None:
            return
        if not phrases:
            raise ValueError("prompt_contains must list at least one phrase")
        if any(not phrase.strip() for phrase in phrases):
            raise ValueError("prompt_contains must not hold a blank phrase")


@dataclass(frozen=True, slots=True)
class RoutePolicy:
    """
    The whole routing choice.

    :ivar str default: Alias used when no rule matches.
    :ivar bool sticky: Keep the loaded model unless a rule is hard.
    :ivar tuple[RouteRule, ...] rules: The rules, in order.
    """

    default: str
    sticky: bool
    rules: tuple[RouteRule, ...]

    def __post_init__(self) -> None:
        """
        Validate the policy.

        :raises ValueError: If ``default`` is blank or ``auto``.
        """
        check_alias("default", self.default)


@dataclass(frozen=True, slots=True)
class RouteDecision:
    """
    The model chosen for a request.

    :ivar str model: The model alias to send the request to.
    :ivar str reason: A short account of why it was chosen.
    """

    model: str
    reason: str


def check_alias(name: str, alias: str) -> None:
    """
    Check that a field names a real model.

    :param str name: The field name, for the message.
    :param str alias: The value to check.
    :raises ValueError: If it is blank or ``auto``.
    """
    if not alias.strip():
        raise ValueError(f"{name} must not be blank")
    if alias == AUTO:
        raise ValueError(f"{name} must not be {AUTO!r}, a model is needed")
