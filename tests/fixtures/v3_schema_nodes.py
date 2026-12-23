"""V3 nodes for the real-schema contract (test_v3_get_schema.py).

SchemaOut is an output node with plain-data fields set away from their
defaults; its finalized schema carries Hidden members (finalize() adds
prompt and extra_pnginfo to an output node). LoopStart declares
loop_boundary="start" and has no End Loop anywhere, so a prompt in which it
feeds SchemaOut is one ComfyUI rejects.
"""

from comfy_api.latest import io


class SchemaOut(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SchemaOut", display_name="Schema Out", category="comfy-env/test",
            description="an output node for the schema contract",
            search_aliases=["schema alias", "another alias"],
            inputs=[io.Int.Input("x", optional=True)],
            is_output_node=True, is_experimental=True, not_idempotent=True,
            essentials_category="Basic",
        )

    @classmethod
    def execute(cls, x=None):
        return io.NodeOutput()


class LoopStart(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="LoopStart", outputs=[io.Int.Output()],
                         loop_boundary="start")

    @classmethod
    def execute(cls):
        return io.NodeOutput(1)


NODE_CLASS_MAPPINGS = {"SchemaOut": SchemaOut, "LoopStart": LoopStart}
