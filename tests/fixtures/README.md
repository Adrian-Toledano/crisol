# Fixtures

`nvidia_smi_*.csv` are NOT recorded from a real GPU. They were written by
hand from the documented `nvidia-smi --format=csv,noheader,nounits` output.
Re-record them on a machine with an NVIDIA GPU when one is available.

`llamaswap_*.json` are NOT recorded from a live server. They were built from
the llama-swap v280 source (`internal/server/api.go`, `apigroup.go`,
`server.go`), except `llamaswap_models.json`, which follows the standard
OpenAI model list (not checked in the source). Re-record them against a real
server when one is available (slow tests).
