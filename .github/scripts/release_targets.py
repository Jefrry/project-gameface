from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True)
class ReleaseTarget:
    platform: str
    architecture: str
    runner: str
    python_version: str

    @property
    def archive_name(self) -> str:
        return f"project-gameface-{self.platform}-{self.architecture}.zip"


WINDOWS_X64 = ReleaseTarget("windows", "x64", "windows-2022", "3.9.13")
RELEASE_TARGETS = (WINDOWS_X64,)


def required_archive_names(targets: Sequence[ReleaseTarget]) -> list[str]:
    names = [target.archive_name for target in targets]
    if not names or len(set(names)) != len(names):
        raise ValueError("Release targets must define a non-empty set of unique archive names")
    return names


def main() -> None:
    names = required_archive_names(RELEASE_TARGETS)
    matrix = {"include": [dict(asdict(target), archive=name) for target, name in zip(RELEASE_TARGETS, names)]}
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"matrix={json.dumps(matrix)}\n")


if __name__ == "__main__":
    main()
