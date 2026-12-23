"""Contract: a V3 stand-in answers GET_SCHEMA() with the real node's schema.

ComfyUI asks a V3 class about its schema through GET_SCHEMA(): validate_prompt
reads loop_boundary off every V3 class in a prompt, and later ComfyUI versions
add fields. The scan runs the real class in the isolated env and records every
plain-data field of its finalized schema; the stand-in's define_schema builds
an io.Schema from them, and ComfyUI's own GET_SCHEMA runs on it unchanged.

Needs a ComfyUI checkout: set COMFYUI_DIR. Skipped otherwise.
"""

import asyncio
import dataclasses
import enum
import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

import comfy_env.isolation.metadata as md

pytestmark = pytest.mark.comfyui

COMFYUI_DIR = os.environ.get("COMFYUI_DIR")
if not COMFYUI_DIR:
    pytest.skip("COMFYUI_DIR not set", allow_module_level=True)

FIXTURES = Path(__file__).parent / "fixtures"


def _parse_cpu_args():
    sys.path.insert(0, COMFYUI_DIR)
    import comfy.options
    comfy.options.enable_args_parsing()
    if "--cpu" not in sys.argv:
        sys.argv = [sys.argv[0], "--cpu"]
    import comfy.cli_args  # noqa: F401
    sys.path.remove(COMFYUI_DIR)


_parse_cpu_args()


def _plain(v):
    """The scan's capture predicate: JSON-shaped (_json_shaped in the scan
    script) and no Enum, at the top or in a list."""
    if isinstance(v, enum.Enum):
        return False
    if isinstance(v, (list, tuple)):
        return all(not isinstance(x, enum.Enum) and (x is None or isinstance(x, (str, bool, int, float)))
                   for x in v)
    return v is None or isinstance(v, (str, bool, int, float))


@pytest.fixture(scope="module")
def scan(tmp_path_factory):
    """(scan payload, env_dir, package_root, real classes) for v3_schema_nodes.py."""
    root = tmp_path_factory.mktemp("v3schema")
    pkg = root / "spack"
    pkg.mkdir()
    shutil.copy(FIXTURES / "v3_schema_nodes.py", pkg / "node.py")
    (pkg / "__init__.py").write_text("from .node import *\n", encoding="utf-8")
    env_dir = root / "env"; (env_dir / "bin").mkdir(parents=True)
    # A wrapper, not a symlink: a venv python located through a symlink
    # loses its pyvenv.cfg and runs as the bare base interpreter.
    launcher = env_dir / "bin" / "python"
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    payload = md.fetch_metadata(env_dir, "spack", root, env_vars={"COMFYUI_BASE": COMFYUI_DIR})
    sys.path.insert(0, COMFYUI_DIR)
    try:
        spec = importlib.util.spec_from_file_location("_cev_v3_schema_nodes",
                                                      FIXTURES / "v3_schema_nodes.py")
        real = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(real)
        yield payload, env_dir, root, real.NODE_CLASS_MAPPINGS
    finally:
        sys.path.remove(COMFYUI_DIR)


def _stand_in(scan, name):
    payload, env_dir, root, _ = scan
    meta = dict(payload["nodes"][name])
    return md.build_proxy_class(node_name=name, meta=meta, env_dir=env_dir,
                                package_root=root, sys_path=[COMFYUI_DIR], env_vars={})


@pytest.mark.parametrize("name", ["SchemaOut", "LoopStart"])
def test_every_plain_field_of_the_schema_matches_the_real_class(scan, name):
    real = scan[3][name].GET_SCHEMA()
    got = _stand_in(scan, name).GET_SCHEMA()
    plain = [f.name for f in dataclasses.fields(real) if _plain(getattr(real, f.name))]
    assert {"is_experimental", "search_aliases", "loop_boundary"} <= set(plain)
    assert {f: getattr(got, f, "<missing>") for f in plain} == {f: getattr(real, f) for f in plain}


def test_the_output_node_schema_carries_real_hidden_members(scan):
    from comfy_api.latest import io
    real = scan[3]["SchemaOut"].GET_SCHEMA()
    got = _stand_in(scan, "SchemaOut").GET_SCHEMA()
    hidden = getattr(got, "hidden", None)
    assert hidden == real.hidden
    assert hidden and all(type(h) is io.Hidden for h in hidden), hidden


@pytest.mark.parametrize("name", ["SchemaOut", "LoopStart"])
def test_scalar_and_output_shadows_match_the_real_class(scan, name):
    real_cls = scan[3][name]
    cls = _stand_in(scan, name)
    assert cls.EXPERIMENTAL == real_cls.EXPERIMENTAL
    assert cls.CATEGORY == real_cls.CATEGORY
    assert cls.NOT_IDEMPOTENT == real_cls.NOT_IDEMPOTENT
    assert list(cls.RETURN_TYPES) == list(real_cls.RETURN_TYPES)


@pytest.fixture()
def registered(scan):
    sys.path.insert(0, COMFYUI_DIR)
    import nodes
    added = {"_CEV_SchemaOut": _stand_in(scan, "SchemaOut"),
             "_CEV_LoopStart": _stand_in(scan, "LoopStart")}
    nodes.NODE_CLASS_MAPPINGS.update(added)
    try:
        yield
    finally:
        for k in added:
            nodes.NODE_CLASS_MAPPINGS.pop(k, None)
        sys.path.remove(COMFYUI_DIR)


def _validate(prompt):
    import execution
    return asyncio.run(execution.validate_prompt("p-schema", prompt, None))


def test_validate_prompt_accepts_the_output_node_alone(registered):
    valid, err, good, errs = _validate({"1": {"class_type": "_CEV_SchemaOut", "inputs": {}}})
    assert valid, (err, errs)


def test_validate_prompt_rejects_an_unpaired_loop_start_feeding_an_output(registered):
    """validate_loops keeps only start nodes reached from an output, so the
    link is what makes the scanned loop_boundary decide the verdict."""
    valid, err, good, errs = _validate({
        "1": {"class_type": "_CEV_SchemaOut", "inputs": {"x": ["2", 0]}},
        "2": {"class_type": "_CEV_LoopStart", "inputs": {}},
    })
    assert not valid
    loop_errors = {e.get("extra_info", {}).get("loop_error_type")
                   for n in errs.values() for e in n["errors"]}
    assert "loop_start_without_end" in loop_errors, (err, errs)


@pytest.mark.parametrize("error", [None, "FINALIZE_SCHEMA exploded"])
def test_a_payload_without_schema_fields_does_not_build(scan, error):
    meta = dict(scan[0]["nodes"]["SchemaOut"])
    assert meta.get("node_info_v1") is not None
    meta.pop("schema_fields", None)
    if error:
        meta["v3_capture_error"] = error
    with pytest.raises(RuntimeError, match=error or "SchemaOut"):
        md.build_proxy_class(node_name="SchemaOut", meta=meta, env_dir=scan[1],
                             package_root=scan[2], sys_path=[], env_vars={})
