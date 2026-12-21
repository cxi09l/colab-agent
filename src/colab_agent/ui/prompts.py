import re
from collections.abc import Iterable
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent

from ..agent.tools.files import walk
from .commands import COMMANDS


class Suggestions(Completer):
    def __init__(self, root: Path):
        self.root = root

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        word = document.get_word_before_cursor(pattern=re.compile(r"\S+"))
        if word.startswith("/"):
            for name in COMMANDS:
                if name.startswith(word):
                    yield Completion(name, start_position=-len(word))
        elif word.startswith("@"):
            for file in walk(self.root, self.root):
                path = file.relative_to(self.root).as_posix()
                if path.startswith(word[1:]):
                    value = f'@"{path}"' if " " in path else "@" + path
                    yield Completion(value, start_position=-len(word))


def prompt(root: Path, history: list[str]) -> PromptSession[str]:
    bindings = KeyBindings()

    @bindings.add("escape", "enter")
    @bindings.add("c-j")
    def newline(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    @bindings.add("enter")
    def submit(event: KeyPressEvent) -> None:
        event.current_buffer.validate_and_handle()

    return PromptSession(
        "│ ❯ ",
        multiline=True,
        prompt_continuation="│   ",
        bottom_toolbar="╰─ Enter send · Alt+Enter newline · /help · @file",
        completer=Suggestions(root),
        complete_in_thread=True,
        key_bindings=bindings,
        history=InMemoryHistory(history),
    )
