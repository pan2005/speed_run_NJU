from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class AssignmentPackage:
    source_name: str
    assignment_dir: Path
    todo: dict
    activity: dict
    classification: dict
    sources: list[dict] = field(default_factory=list)


class AssignmentSource(Protocol):
    name: str

    def collect(self) -> tuple[list[AssignmentPackage], dict]:
        """Return normalized assignment packages and raw source payload for audit."""
