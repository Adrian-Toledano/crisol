"""Composition root: the only package that instantiates adapters.

Everything else receives ports. To add an engine, add a branch in the
module of its command group and nowhere else. Each group lives in its own
module, so a command loads only the wiring it needs; this package loads
none of them until a name is asked for. The imports under
`TYPE_CHECKING` give the type checker the names.

The file is ordered constants, then functions.
"""
# ruff: noqa: I001

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crisol.bootstrap.container import (
        Container as Container,
        build_container as build_container,
    )
    from crisol.bootstrap.doctor_sources import (
        build_compose_env as build_compose_env,
        build_deep_probes as build_deep_probes,
        build_image_tags as build_image_tags,
        build_model_files as build_model_files,
        build_served_models as build_served_models,
        build_ui_probe as build_ui_probe,
    )
    from crisol.bootstrap.models import (
        LLAMA_SWAP_SERVICE as LLAMA_SWAP_SERVICE,
        build_apply_tools as build_apply_tools,
        build_config_writer as build_config_writer,
        build_edit_tools as build_edit_tools,
        build_editor_source as build_editor_source,
        build_editors as build_editors,
        build_header_parser as build_header_parser,
        build_model_catalog as build_model_catalog,
        build_model_store as build_model_store,
        build_remove_tools as build_remove_tools,
        build_route_policy as build_route_policy,
        build_running_ids as build_running_ids,
        build_safe_writer as build_safe_writer,
    )
    from crisol.bootstrap.perf import (
        PERF_BASELINE_DOC as PERF_BASELINE_DOC,
        PERF_FIXTURES as PERF_FIXTURES,
        PERF_FOREIGN_GPU_MB as PERF_FOREIGN_GPU_MB,
        PERF_GPU_SETTLE_S as PERF_GPU_SETTLE_S,
        REPO_PARENTS as REPO_PARENTS,
        build_perf_facts as build_perf_facts,
        build_perf_parts as build_perf_parts,
        find_repo_root as find_repo_root,
    )
    from crisol.bootstrap.ports import (
        FAKE_RUNTIME_MODEL_ID as FAKE_RUNTIME_MODEL_ID,
        build_fake_registry as build_fake_registry,
        build_hardware as build_hardware,
        build_model_config_source as build_model_config_source,
        build_provider as build_provider,
        build_registry as build_registry,
        build_runtime as build_runtime,
    )
    from crisol.bootstrap.runtime import (
        build_recover_tools as build_recover_tools,
        build_runtime_tools as build_runtime_tools,
    )
    from crisol.bootstrap.tune import (
        FALLBACK_CONTEXT as FALLBACK_CONTEXT,
        build_expected_context as build_expected_context,
        build_gpu_sensor as build_gpu_sensor,
        build_reload_check as build_reload_check,
        build_run_deps as build_run_deps,
        build_scratch_tools as build_scratch_tools,
        build_tune_parts as build_tune_parts,
        build_tune_tools as build_tune_tools,
        find_model as find_model,
        pick_sensor as pick_sensor,
        read_header as read_header,
        read_prompt as read_prompt,
    )
    from crisol.bootstrap.ui import (
        build_ui_controller as build_ui_controller,
        build_ui_readiness as build_ui_readiness,
    )

HOME_OF_NAME = {
    "FAKE_RUNTIME_MODEL_ID": "ports",
    "build_fake_registry": "ports",
    "build_hardware": "ports",
    "build_model_config_source": "ports",
    "build_provider": "ports",
    "build_registry": "ports",
    "build_runtime": "ports",
    "Container": "container",
    "build_container": "container",
    "LLAMA_SWAP_SERVICE": "models",
    "build_apply_tools": "models",
    "build_config_writer": "models",
    "build_edit_tools": "models",
    "build_editor_source": "models",
    "build_editors": "models",
    "build_header_parser": "models",
    "build_model_catalog": "models",
    "build_model_store": "models",
    "build_remove_tools": "models",
    "build_route_policy": "models",
    "build_running_ids": "models",
    "build_safe_writer": "models",
    "build_recover_tools": "runtime",
    "build_runtime_tools": "runtime",
    "build_ui_controller": "ui",
    "build_ui_readiness": "ui",
    "build_compose_env": "doctor_sources",
    "build_deep_probes": "doctor_sources",
    "build_image_tags": "doctor_sources",
    "build_model_files": "doctor_sources",
    "build_served_models": "doctor_sources",
    "build_ui_probe": "doctor_sources",
    "FALLBACK_CONTEXT": "tune",
    "build_expected_context": "tune",
    "build_gpu_sensor": "tune",
    "build_reload_check": "tune",
    "build_run_deps": "tune",
    "build_scratch_tools": "tune",
    "build_tune_parts": "tune",
    "build_tune_tools": "tune",
    "find_model": "tune",
    "pick_sensor": "tune",
    "read_header": "tune",
    "read_prompt": "tune",
    "PERF_BASELINE_DOC": "perf",
    "PERF_FIXTURES": "perf",
    "PERF_FOREIGN_GPU_MB": "perf",
    "PERF_GPU_SETTLE_S": "perf",
    "REPO_PARENTS": "perf",
    "build_perf_facts": "perf",
    "build_perf_parts": "perf",
    "find_repo_root": "perf",
}


def __getattr__(name: str) -> Any:
    """
    Load a wiring name from the module of its group, on first use.

    :param str name: A public name of one of the wiring modules.
    :returns: The object of that name.
    :rtype: Any
    :raises AttributeError: If no wiring module has that name.
    """
    home = HOME_OF_NAME.get(name)
    if home is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(f"{__name__}.{home}")
    return getattr(module, name)
