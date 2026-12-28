import argparse
import json
import os
from pathlib import Path
import subprocess
from typing import Sequence

from release_assets import collect_release_assets


REPOSITORY = "Jefrry/project-gameface"
REPOSITORY_API_PATH = f"repos/{REPOSITORY}"


def gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], check=True, capture_output=True, encoding="utf-8")
    return result.stdout.strip()


def create_draft(tag: str, commit: str, assets: Sequence[Path]) -> str:
    pages = json.loads(gh("api", f"{REPOSITORY_API_PATH}/releases?per_page=100", "--paginate", "--slurp"))
    for page in pages:
        for release in page:
            if release["tag_name"] == tag:
                status = "A draft" if release["draft"] else "A published release"
                raise ValueError(f"{status} already exists for {tag}.")

    ref_name = f"refs/tags/{tag}"
    refs = json.loads(gh("api", f"{REPOSITORY_API_PATH}/git/matching-refs/tags/{tag}"))
    ref = next((ref for ref in refs if ref["ref"] == ref_name), None)
    if ref is None:
        # Reserve the build commit with a create-only ref before asking GitHub to draft the release.
        gh("api", f"{REPOSITORY_API_PATH}/git/refs", "--method", "POST", "-f", f"ref={ref_name}", "-f", f"sha={commit}")
    else:
        target = ref["object"]
        while target["type"] == "tag":
            target = json.loads(gh("api", f"{REPOSITORY_API_PATH}/git/tags/{target['sha']}"))["object"]
        if target["type"] != "commit" or target["sha"] != commit:
            raise ValueError(f"Tag {tag} points to {target['sha']}, expected build commit {commit}.")

    return gh(
        "release", "create", tag,
        "--repo", REPOSITORY, "--target", commit, "--verify-tag",
        "--draft", "--generate-notes", "--latest=false",
        *map(str, assets),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a Gameface release draft from all required release assets.")
    parser.add_argument("tag")
    parser.add_argument("commit")
    parser.add_argument("assets", type=Path)
    args = parser.parse_args()
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        parser.error("GITHUB_STEP_SUMMARY must be set")
    try:
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            assets = collect_release_assets(args.assets, args.tag, args.commit)
            url = create_draft(args.tag, args.commit, assets)
            print(f"Created release draft for {args.tag}: {url}")
            summary.write(f"### [Release draft {args.tag}]({url})\n\n")
            summary.write(f"Build commit `{args.commit}`\n\n")
            for asset in assets:
                summary.write(f"- `{asset.name}`\n")
    except subprocess.CalledProcessError as error:
        print(f"::error::GitHub CLI failed: {error.stderr.strip()}")
        raise SystemExit(1)
    except (OSError, ValueError) as error:
        print(f"::error::{error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
