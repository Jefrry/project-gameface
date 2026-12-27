import ast
import os
from pathlib import Path
import re


VERSION_SOURCE = Path("src/config_manager.py")


def read_version(source: Path) -> str:
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    assignments = [
        statement.value
        for statement in tree.body
        if isinstance(statement, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "VERSION" for target in statement.targets)
    ]
    component = r"(?:0|[1-9][0-9]*)"
    if len(assignments) == 1 and isinstance(assignments[0], ast.Constant):
        version = assignments[0].value
        if isinstance(version, str) and re.fullmatch(rf"{component}\.{component}\.{component}", version):
            return version
    raise ValueError(f"{source} must define VERSION once as a string in MAJOR.MINOR.PATCH format")


def main() -> None:
    ref = os.environ.get("GITHUB_REF")
    if ref != "refs/heads/main":
        raise ValueError(f"Release builds can run only from refs/heads/main (got {ref!r}).")

    version = read_version(VERSION_SOURCE)
    tag = f"v{version}"
    commit = os.environ["GITHUB_SHA"]
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"version={version}\ntag={tag}\ncommit={commit}\n")
    print(f"Release version {version}, tag {tag}, source commit {commit}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, SyntaxError, ValueError) as error:
        print(f"::error::{error}")
        raise SystemExit(1)
