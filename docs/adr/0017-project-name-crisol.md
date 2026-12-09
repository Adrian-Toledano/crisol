# ADR-0017: Project name: Crisol

- Status: Accepted
- Date: 2026-12-08

## Context

The project needs one name for the repository, the command line tool and the import package. A
crisol (crucible) is a vessel in which material is refined through repeated heat, which matches
the generate, critique, refine loop at the centre of the project.

The name `crisol` is already taken on PyPI by an unrelated compute-dispatcher project.

Names considered and rejected: LoLLA, Forja, Fragua (taken), Yunque (conflicts with Tencent's
YunqueAgent), Navaja, Taller (taken and crowded on GitHub).

## Decision

- Repository, CLI command and import package: `crisol`.
- PyPI distribution name: `crisol-ai`.

## Consequences

- `pip install crisol-ai` installs the `crisol` command and the `crisol` package.
- Documentation must say "install `crisol-ai`, import `crisol`" wherever installation appears.
