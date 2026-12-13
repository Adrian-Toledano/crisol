# Fixtures

`nvidia_smi_*.csv` are recorded `nvidia-smi` outputs.

`llamaswap_*.json` are NOT recorded from a live server. They were built from
the llama-swap v280 source (`internal/server/api.go`, `apigroup.go`,
`server.go`), except `llamaswap_models.json`, which follows the standard
OpenAI model list (not checked in the source). Re-record them against a real
server when one is available (slow tests).
