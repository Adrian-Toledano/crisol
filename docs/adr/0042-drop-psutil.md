# ADR-0042: Drop psutil

- Status: Accepted (2026-12-22)
- Date: 2026-12-22

## Context

`psutil` was used in one place, to read the total RAM for the hardware profile. It carries a
compiled wheel and a second pin for its type stubs. The target machine is Linux, where the same
number is the `MemTotal` line of `/proc/meminfo` (in kB). Phase 15 finding cda-07.

## Decision

Remove `psutil` and `types-psutil`. `meminfo_ram_total_mb` reads `MemTotal` and floors it to
MiB, which is the value psutil gave on Linux. When the file is missing or has no readable
`MemTotal` line (a non-Linux system), it returns 0 MiB, which the profile already treats as
"RAM unknown". No port changes.

## Consequences

One runtime dependency less. On a system without `/proc/meminfo` the RAM is reported as 0 until
an adapter for that system is written.
