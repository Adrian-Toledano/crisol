"""`crisol perf`: the command group for performance measurement.

The group is an empty shell. The commands are added by their own modules
and the group is registered in `main.py` at integration.
"""

import typer

PERF_HELP = "Time Crisol's own commands, the stack and the memory it uses."

perf_app = typer.Typer(no_args_is_help=True, help=PERF_HELP)
