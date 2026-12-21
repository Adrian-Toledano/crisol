# Performance baseline

- Commit: a9f52acf927a9252dda760f6d6a3a7091f784f92
- Machine: Intel(R) Core(TM) i7-8700 CPU @ 3.20GHz; 64139 MiB RAM; NVIDIA GeForce RTX 4060, 8188 MiB; driver 595.112.07
- llama-swap build: v280-cuda-b13119
- Version: 0.7.1
- Date: 2026-12-20
- N: 1 to 7

## cli

| probe | n | median (s) | range (s) | ratio to baseline | status |
|---|---|---|---|---|---|
| cli.doctor_deep | 3 | 4.322 | 4.308 to 4.357 | - | partial |
| cli.doctor | 3 | 0.704 | 0.703 to 0.719 | - | ok |
| cli.model_list | 3 | 0.515 | 0.514 to 0.524 | - | ok |
| cli.model_apply | 3 | 0.498 | 0.489 to 0.522 | - | ok |
| cli.help | 7 | 0.482 | 0.480 to 0.489 | - | ok |
| cli.connect_continue | 3 | 0.454 | 0.445 to 0.455 | - | ok |
| cli.version | 7 | 0.445 | 0.438 to 0.452 | - | ok |
| cli.imports | 1 | 0.432 | 0.432 to 0.432 | - | ok |
| cli.ui_start | 1 | 0.000 | 0.000 to 0.000 | - | refused |

## stack

| probe | n | median (s) | range (s) | ratio to baseline | status |
|---|---|---|---|---|---|
| stack.load | 3 | 1.392 | 1.390 to 1.396 | - | ok |
| stack.vram | 3 | 1.357 | 1.355 to 1.394 | - | ok |
| stack.unload | 3 | 0.136 | 0.135 to 0.136 | - | ok |
| stack.first_token | 3 | 0.039 | 0.039 to 0.039 | - | ok |
| stack.tokens_per_s (s per token, 107.8 tokens/s) | 3 | 0.009 | 0.009 to 0.009 | - | ok |

## stack, swap first and second call

| probe | n | median (s) | range (s) | ratio to baseline | status |
|---|---|---|---|---|---|
| stack.swap.first | 3 | 2.633 | 2.626 to 2.635 | - | ok |
| stack.swap.second | 3 | 0.178 | 0.178 to 0.179 | - | ok |

## memory

| probe | n | median (s) | range (s) | ratio to baseline | status |
|---|---|---|---|---|---|
| memory.rss_tune_plan | 3 | 0.554 | 0.547 to 0.568 | - | ok |
| memory.rss_help | 3 | 0.498 | 0.496 to 0.512 | - | ok |

## tooling

The first sitting's `tooling.*` rows were `partial` because the shell had the `CRISOL_PROVIDER`, `CRISOL_RUNTIME`, `CRISOL_REGISTRY` and `CRISOL_HARDWARE` variables set for the GPU sitting, and one settings test then failed (pytest exit code 1). They are replaced here by a clean run without those variables (all `ok`, fast suite about 38 s) taken at the 0.8.0 code. The other sections were measured at the 0.7.1 code; 0.8.0 adds only the timestamp fix.

| probe | n | median (s) | range (s) | ratio to baseline | status |
|---|---|---|---|---|---|
| tooling.suite.fast | 1 | 37.590 | 37.590 to 37.590 | - | ok |
| tooling.test.call.tests/integration/test_tune_flow.py::test_the_whole_tune_flow_on_fakes | 1 | 10.130 | 10.130 to 10.130 | - | ok |
| tooling.test.call.tests/unit/scripts/test_perf_tooling.py::test_runner_kills_the_whole_group_on_timeout | 1 | 0.550 | 0.550 to 0.550 | - | ok |
| tooling.test.call.tests/integration/test_perf_flow.py::test_the_whole_perf_flow_on_fakes | 1 | 0.520 | 0.520 to 0.520 | - | ok |
| tooling.test.call.tests/unit/entrypoints/cli/test_main.py::test_every_help_hides_the_raw_rest_fields | 1 | 0.490 | 0.490 to 0.490 | - | ok |
| tooling.test.call.tests/unit/test_bootstrap.py::test_importing_bootstrap_does_not_import_huggingface_hub | 1 | 0.460 | 0.460 to 0.460 | - | ok |
| tooling.test.call.tests/unit/infrastructure/perf/test_system.py::test_run_exec_stops_a_child_that_runs_too_long | 1 | 0.200 | 0.200 to 0.200 | - | ok |
| tooling.test.call.tests/unit/infrastructure/test_nvidia_smi.py::test_run_command_raises_when_the_command_hangs | 1 | 0.200 | 0.200 to 0.200 | - | ok |
| tooling.test.call.tests/unit/deploy/test_install_prereqs.py::test_dry_run_upgrade_prints_only_the_upgrade_plan | 1 | 0.180 | 0.180 to 0.180 | - | ok |
| tooling.test.call.tests/unit/infrastructure/modelstore/test_hub_store.py::test_the_module_imports_without_the_library | 1 | 0.170 | 0.170 to 0.170 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[application-import huggingface_hub] | 1 | 0.160 | 0.160 to 0.160 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[domain-import yaml] | 1 | 0.160 | 0.160 to 0.160 | - | ok |
| tooling.test.call.tests/unit/deploy/test_install_prereqs.py::test_dry_run_uses_the_ubuntu_codename | 1 | 0.160 | 0.160 to 0.160 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[application-import crisol.infrastructure] | 1 | 0.150 | 0.150 to 0.150 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[application-import unsloth] | 1 | 0.150 | 0.150 to 0.150 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[entrypoints-import crisol.infrastructure] | 1 | 0.150 | 0.150 to 0.150 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[infrastructure-import huggingface_hub] | 1 | 0.150 | 0.150 to 0.150 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_real_codebase_satisfies_every_layer_contract | 1 | 0.150 | 0.150 to 0.150 | - | ok |
| tooling.test.call.tests/unit/infrastructure/perf/test_system.py::test_run_peak_kb_reads_the_peak_memory_of_the_child_alone | 1 | 0.150 | 0.150 to 0.150 | - | ok |
| tooling.test.call.tests/unit/application/evals/test_compare.py::test_the_exact_test_never_disagrees_with_the_range | 1 | 0.140 | 0.140 to 0.140 | - | ok |
| tooling.test.call.tests/unit/architecture/test_layer_contracts.py::test_forbidden_import_breaks_a_contract[domain-import httpx] | 1 | 0.140 | 0.140 to 0.140 | - | ok |
