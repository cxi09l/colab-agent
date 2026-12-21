from rich.text import Text


def diff_view(diff: str) -> Text:
    text = Text()
    for line in diff.splitlines():
        style = (
            "cyan"
            if line.startswith("@@")
            else "green"
            if line.startswith("+")
            else "red"
            if line.startswith("-")
            else "dim"
        )
        text.append(line + "\n", style=style)
    return text
