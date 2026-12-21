from rich.console import Console
from rich.theme import Theme


def console(*, stderr: bool = False) -> Console:
    return Console(
        stderr=stderr,
        theme=Theme(
            {"accent": "bold cyan", "warn": "bold yellow", "muted": "dim", "fail": "bold red"}
        ),
        highlight=False,
        markup=False,
    )
