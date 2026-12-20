# Phase 7b checks without the GPU

Date: 2026-12-20. Scope: the IFEval checkers, the BFCL scoring and the
energy of short requests. No GPU, no server and no container was used.
Nothing here was run against a model.

## 1. IFEval checkers against Google's rules

Source read (not run): `instructions.py` and `instructions_util.py` of
`google-research/instruction_following_eval`, fetched as plain text from
the raw GitHub URL on 2026-12-20. The checkers in
`src/crisol/application/evals/ifeval_checks.py` were compared one by one
for the 20 implemented instruction ids.

Result: no behavior divergence found. The regular expressions, the order
of `strip` and `lower`, the quirks and the empty-answer rule (the original
runner scores an empty response as not followed) match. The differences
that exist are the ones already named in the module docstring, plus one
that was missing from it and is now listed:

| Where | Original | Crisol | Effect |
|---|---|---|---|
| keywords, forbidden words, section splitter, postscript marker | used as regular expressions | escaped, matched as text | Only differs when the argument holds regex characters; none of the shipped prompts do. |
| `letter` that is not a-z | replaced by a random letter | counted as written | Only differs on such input; none shipped. |

The "forbidden words" and "section splitter" escapes were not in the
docstring; the docstring now says so.

Not implemented (so not compared): `language:response_language`,
`length_constraints:number_sentences`, `keywords:key_sentences`,
`change_case:*`, `combination:rephrase`, `detectable_format:rephrase`,
`detectable_content` variants beyond placeholders and postscript. Only the
strict check exists; the original also reports a loose one.

Tests added, `tests/unit/application/evals/test_ifeval_parity.py`,
cases (64), all expected values derived by hand from the original code:

- words are runs of `\w` (underscore and digits join, hyphen splits,
  accents count, punctuation alone is zero words);
- letter argument stripped and lowercased, any character counted;
- keyword frequency: stripped keyword, non-overlapping matches;
- existence has no word boundary, forbidden words do (`bad-ish` fails,
  `bad_word` passes);
- sections: splitter stripped, a number is required, no space is required,
  `Section10`, case-sensitive;
- paragraphs: only one whitespace character around `***` is consumed, `***`
  alone is zero paragraphs, `**` is not a divider;
- nth paragraph: split only on `\n\n` (a `\r\n\r\n` text is one paragraph,
  `\n \n` does not split), first word stops at an apostrophe;
- bullets: `*bold* text` at a line start counts as a bullet (a quirk of the
  original regex), `**bold**` does not, indentation is allowed;
- highlights: one line only, blank ones ignored; placeholders: `[]` counts,
  brackets across lines do not; title: `<<>>`, `<<<>>>` and a title across
  two lines do not count;
- JSON: trailing comma, single quotes and leading prose fail, a bare number
  and a fence without newline pass;
- postscript: the marker may sit anywhere in a line, `PS.` and `P.S`
  (without the final dot) are not `P.S.`;
- constrained response: exact, case-sensitive; end phrase: strip first,
  quotes only on the outside; repeat prompt: strip and case-insensitive;
- two responses compared after strip; quotation accepts only straight
  quotes; no-comma counts only the ASCII comma.

One expected value was wrong in the first draft of the tests (the first
word `It's` is `it`, because the apostrophe stops the word) and the code
was right.

## 2. BFCL scoring on messy output

`score_bfcl` reads the structured `tool_calls` of the reply (the llama.cpp
server parses the model's call when it runs with `--jinja`). It does not
parse calls written in the reply text; that is deliberate, since the suite
measures native tool calling. The per-case decisions are in
`tests/unit/application/evals/test_bfcl_messy.py` (30 cases, hand-written
replies). Decisions, per the BFCL rule:

| Messy output | Counts? | Why |
|---|---|---|
| Prose in the reply next to a structured call | yes | Only the call is scored. |
| A call written as text or in a code fence, no structured call | no, with the `--jinja` hint | Native tools are what is measured. |
| Arguments JSON inside a code fence, with prose before, with a trailing comma, double-encoded, or empty | no, "unreadable tool call" | The server should return valid JSON; the BFCL rule needs parsed arguments. |
| Argument order differs | yes | Arguments are a mapping. |
| Optional argument omitted | yes when the item accepts `""` for it | BFCL rule. |
| Optional given with an accepted value | yes | |
| Optional given with another value | no | |
| `"4"` for an integer, `4.0` for an integer, `"50.5"` for a number, `"true"` for a boolean, `true` for an integer, `null` for a string | no | BFCL type check is strict; an int is accepted for `number` only. |
| String differing in case, spaces and punctuation | yes | `standardize_string`. |
| Invented argument, missing required argument | no | BFCL rule. |
| Same call twice, two different calls | no | The single-call categories need exactly one call. |
| Escaped (`__dot__`) or plain dotted name | yes | Name is unescaped before the match. |
| Duplicate key in the arguments | the last wins | Standard JSON parsing. |
| A nested object value | no | See below. |

Bugs found: none in the scoring. Two limits, both already named in the
module docstring and now pinned by a test or recorded here:

- A nested object cannot be an accepted answer: `AnswerValue` has no dict,
  so an item with an object parameter cannot be written. The shipped items
  have none (types in the 40 items: string, integer, number, boolean,
  array). If a later set adds objects, the type and the `_freeze` step
  need a dict case; this is a port of BFCL's `dict` checker and a decision
  for then.
- A function with no parameters: the shipped items have none, so an
  arguments text of `""` (which some servers send for a no-argument call)
  is scored as unreadable. If such items are added, `returned_call` should
  treat an empty text as `{}`.

## 3. Energy of short requests

How it is computed now (`application/tuning/measure.py`,
`energy.py`): per request, energy per token = mean decode power x decode
time / tokens, with decode time = wall time minus time to the first text.
The run value is the median over the measured requests; a request with no
first text, no token or no decode power has none. The decode power is the
mean of the "Power Samples" `Avg` readings taken during decode; that value
is a moving mean over about 2.4 s (spike S2b).

What goes wrong for short requests. If the load steps from `P0` to `P1`
at the start of decode, a trailing mean over a window `w` reaches `P1`
only after `w`. The mean of the smoothed signal over a decode of length
`T` (with `T` at least `w`) is `P1 - (P1 - P0) * w / (2 T)`, so the share
of the power rise that is missed is about `1.2 s / T`. At `T` = 10 s about
12 percent of the rise; at 5 s about 24 percent; below 2.4 s the full
window is not even reached and the value is mostly the previous power.
Prefill before decode already raises the power, so the real bias is
smaller than this bound; the bound is for reading the number, not to
correct it.

When it matters. The default measurement asks for 512 tokens
(`max_tokens`); at 30 to 100 tokens per second that is 5 to 17 s of decode,
so the bias is a fraction of the rise and common to every setting. A
request that stops early (short answer) or a small `max_tokens` is the
case that reads low.

Options considered:

1. Leave it documented (what `docs/runtime.md` says now).
2. Leave a request out of the energy median when its decode time is under
   2.4 s, so a known-biased number is never reported; the energy is
   "unavailable" when no request is long enough.
3. Add a response that reports the decode time or a flag.
4. Correct the number by the formula above.

Not implemented (option 2). Option 2 is small (one constant and one condition in
`request_energy`) but it is not clearly right: a run whose requests are
all short would lose its energy value, although it still ranks settings
against each other as well as a long one (the bias is shared), and it
changes numbers the user already has from v0.7.0. It needs the user's
choice, and about five existing tests that use a 1 s decode time would
change. Option 3 needs a new response in the catalog. Option 4 would
invent precision the sensor does not give.

Smallest honest step, for the user to decide: keep the value, and make the
limit visible where the user chooses a setting. Concretely, a warning line
in `tune plan` when `max_tokens / assumed tokens per second` is under 10 s
(about 12 percent of the rise missed), next to the existing time estimate
in `checks.py`. Done in 0.7.1: the warning is in `tune plan`
(`energy_warnings` in `checks.py`), shown only when `energy_j_per_token` is
a response, since the default 512 tokens at the assumed 100 tokens/s is
5.1 s and would warn on every plan otherwise. `docs/runtime.md` names the
threshold. The energy value itself is unchanged.

## What could not be verified

- The IFEval comparison used the file as fetched on 2026-12-20, not the
  commit the attribution pins; a rule changed between the two would not
  show.
- No checker was run against the original code (execution of downloaded
  code was not allowed); expected values were derived by reading it.
- The energy bound assumes a step change and a trailing mean; the real
  window shape of the driver was not measured here (that needs the GPU).
