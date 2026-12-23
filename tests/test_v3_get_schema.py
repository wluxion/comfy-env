"""Contract: a V3 proxy answers GET_SCHEMA().loop_boundary from its scan.

ComfyUI 0.49's validate_prompt reads GET_SCHEMA().loop_boundary off every V3
class in a prompt. Without a shadow the read reached the define_schema stub,
which raises, and every prompt holding an isolated V3 node got an HTTP 500.
"""

import sys
import types

import pytest


@pytest.fixture()
def md(monkeypatch):
    mm = types.ModuleType("comfy.model_management")
    mm.get_torch_device = lambda: types.SimpleNamespace(type="cpu")
    mm.get_total_memory = lambda dev: 0
    mm.get_free_memory = lambda dev: 0
    comfy_pkg = types.ModuleType("comfy")
    comfy_pkg.model_management = mm
    monkeypatch.setitem(sys.modules, "comfy", comfy_pkg)
    monkeypatch.setitem(sys.modules, "comfy.model_management", mm)

    class _ComfyNode:
        pass

    io_mod = types.ModuleType("comfy_api.latest.io")
    io_mod.ComfyNode = _ComfyNode
    latest = types.ModuleType("comfy_api.latest")
    latest.io = io_mod
    api = types.ModuleType("comfy_api")
    api.latest = latest
    for name, mod in (("comfy_api", api), ("comfy_api.latest", latest),
                      ("comfy_api.latest.io", io_mod)):
        monkeypatch.setitem(sys.modules, name, mod)

    from comfy_env.isolation import metadata
    return metadata


def _meta(**extra):
    m = {
        "module_name": "mypack.nodes", "class_name": "MyNode", "function": "run",
        "input_types": {"required": {"x": ("INT", {})}},
        "return_types": ["IMAGE"], "return_names": ["image"],
        "category": "test", "output_node": True, "is_v3": True,
        "node_info_v1": {
            "input": {"required": {"x": ("INT", {})}},
            "output": ["IMAGE"], "output_name": ["image"],
            "output_is_list": [False], "category": "test",
            "name": "MyNode", "display_name": "My Node",
            "description": "", "output_node": True,
        },
    }
    m.update(extra)
    return m


def _build(md, meta, tmp_path):
    return md.build_proxy_class(
        node_name="MyNode", meta=meta, env_dir=tmp_path,
        package_root=tmp_path, sys_path=[], env_vars={},
    )


@pytest.mark.parametrize("boundary", ["start", "end"])
def test_get_schema_returns_the_scanned_loop_boundary(md, tmp_path, boundary):
    cls = _build(md, _meta(loop_boundary=boundary), tmp_path)
    assert cls.GET_SCHEMA().loop_boundary == boundary


def test_get_schema_answers_none_when_the_scan_recorded_no_boundary(md, tmp_path):
    cls = _build(md, _meta(), tmp_path)
    assert cls.GET_SCHEMA().loop_boundary is None
