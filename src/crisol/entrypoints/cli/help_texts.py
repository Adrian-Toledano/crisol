"""Help texts of the command groups, light to import.

They live apart so `crisol --help` can list the groups without importing
them. The file holds constants only.
"""

BENCH_HELP = "Measure a model's speed and VRAM with fixed prompts."
CHAT_HELP = "Chat with a model. Without a prompt, start a conversation."
DOCTOR_HELP = "Check the server, the default model, the GPU and Open WebUI."
CONNECT_HELP = (
    "Print the settings that connect other programs to the local models."
)
MODEL_HELP = (
    "List, show, pull, pin, add, set, remove and apply the models of "
    "config/models.yaml, and route to see which one the rules would pick."
)
PERF_HELP = "Time Crisol's own commands, the stack and the memory it uses."
RUNTIME_HELP = "Show and unload the models llama-swap has loaded."
RECOVER_HELP = (
    "Free a GPU that stays held: unload every model, then recreate the "
    "llama-swap container. Asks first; --yes skips the question."
)
TUNE_HELP = (
    "Tune a model's server settings with designed experiments: plan, "
    "measure, choose, confirm, apply."
)
UI_HELP = (
    "Start, stop and open Open WebUI (on llama-swap). Without a command, "
    "it starts Open WebUI (if it is not running) and then opens it in the "
    "browser."
)
