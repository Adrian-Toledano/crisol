"""The architecture decision records and the docs that cite them.

Standard library only. The file is ordered constants, then functions.
"""

import re
from pathlib import Path

from tests.unit.docs_support import ROOT, current_docs, doc_name

ADR_DIR = ROOT / "docs/adr"
STATUS_LINE = re.compile(r"^- Status: (\w+)", re.MULTILINE)
STATUS_WORDS = ("Accepted", "Proposed", "Superseded", "Rejected")
ADR_PATH = re.compile(r"adr/(\d{4}-[a-z0-9-]+\.md)")
ADR_NUMBER = re.compile(r"\bADR-(\d{4})\b")

# ADRs a doc cites although no file exists: the plan says they were
# planned and never written (docs/plan.md, "ADR-0009 to 0014 and 0016").
# Key: (document, ADR number). The value is the reason.
ALLOWED_UNWRITTEN = {
    ("docs/plan.md", "0009"): "planned, never written, said so in the plan",
    ("docs/plan.md", "0011"): "planned, never written, said so in the plan",
    ("docs/plan.md", "0016"): "planned, never written, said so in the plan",
}


def adr_files() -> list[Path]:
    """
    List the ADR files, without the template.

    :returns: The numbered ADR files, in order.
    :rtype: list[Path]
    """
    return [
        p for p in sorted(ADR_DIR.glob("[0-9]*.md")) if p.stem[:4] != "0000"
    ]


def adrs_without_status() -> list[str]:
    """
    List the ADRs whose `- Status:` line is missing or unknown.

    :returns: One line per ADR, with the file name.
    :rtype: list[str]
    """
    problems = []
    for path in adr_files():
        found = STATUS_LINE.search(path.read_text(encoding="utf-8"))
        if found is None or found.group(1) not in STATUS_WORDS:
            problems.append(path.name)
    return problems


def missing_adr_references() -> list[str]:
    """
    List the ADRs that a current doc cites but that have no file.

    A doc cites an ADR as a path (`adr/0040-faster-evals.md`) or by its
    number (`ADR-0040`).

    :returns: One line per missing ADR, naming the document.
    :rtype: list[str]
    """
    names = {path.name for path in ADR_DIR.glob("[0-9]*.md")}
    numbers = {name[:4] for name in names}
    problems = []
    for path in current_docs():
        text = path.read_text(encoding="utf-8")
        for name in ADR_PATH.findall(text):
            if name not in names:
                problems.append(f"{doc_name(path)}: {name}")
        for number in ADR_NUMBER.findall(text):
            allowed = (doc_name(path), number) in ALLOWED_UNWRITTEN
            if number not in numbers and not allowed:
                problems.append(f"{doc_name(path)}: ADR-{number}")
    return sorted(set(problems))
