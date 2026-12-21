from functools import partial
from pathlib import Path
from typing import Any

from ...llm.types import ToolCall
from ...runtime.manager import RuntimeManager
from .base import Arguments, Prepared, Tool, ToolSchema
from .colab_exec import Python, run_colab
from .files import Edit, Files, Grep, ListFiles, Read, Write
from .shell import Shell, run_local_shell


class Registry:
    def __init__(self, root: Path, manager: RuntimeManager):
        cfg = manager.cfg.agent
        files = Files(root, cfg.max_output_chars)
        self.tools: dict[str, tuple[ToolSchema, Tool]] = {}
        self.register(
            "read_file", "Read numbered UTF-8 lines, inclusive and 1-based.", Read, files.read_file
        )
        self.register("list_files", "List matching workspace files.", ListFiles, files.list_files)
        self.register("grep_files", "Search workspace lines using a regex.", Grep, files.grep_files)
        self.register("write_file", "Create or replace a UTF-8 file.", Write, files.write_file)
        self.register(
            "edit_file", "Replace one unique literal text occurrence.", Edit, files.edit_file
        )
        self.register(
            "run_local_shell",
            "Run a local shell command in the workspace.",
            Shell,
            partial(run_local_shell, root, cfg.max_output_chars, cfg.shell_timeout_s),
        )
        self.register(
            "run_colab_python",
            "Run code on the active Colab kernel.",
            Python,
            partial(run_colab, manager),
        )
        self.register(
            "run_colab_shell", "Run bash in the Colab VM.", Shell, partial(run_colab, manager)
        )

    def register(self, name: str, description: str, args: type[Arguments], tool: Tool) -> None:
        self.tools[name] = (ToolSchema(name, description, args), tool)

    def schemas(self) -> list[dict[str, Any]]:
        return [s.wire() for s, _ in self.tools.values()]

    def prepare(self, call: ToolCall) -> Prepared:
        if call.name not in self.tools:
            raise ValueError(f"Unknown tool: {call.name}")
        schema, tool = self.tools[call.name]
        return tool(**schema.arguments.model_validate(call.arguments).model_dump())
