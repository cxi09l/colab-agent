from dataclasses import dataclass, field

from ..config import Mode

READ = {"read_file", "list_files", "grep_files"}
EDITS = {"edit_file", "write_file"}


@dataclass
class Permissions:
    mode: Mode
    allowed: set[str] = field(default_factory=set)

    def automatic(self, name: str, outside: bool = False) -> str | None:
        if outside and self.mode != "yolo":
            return None
        if name in READ:
            return "read-only"
        if name in self.allowed:
            return "session"
        if self.mode == "yolo" or self.mode == "auto-edits" and name in EDITS:
            return self.mode
        return None

    def decide(self, name: str, choice: str) -> bool:
        if choice == "a":
            self.allowed.add(name)
        return choice in ("a", "y")
