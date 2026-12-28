import argparse
import json
import os
from pathlib import Path
import subprocess
from typing import Optional, Sequence, TypedDict
from urllib.parse import quote

from release_assets import collect_release_assets


REPOSITORY = "Jefrry/project-gameface"
REPOSITORY_API_PATH = f"repos/{REPOSITORY}"
RELEASES_API_PATH = f"{REPOSITORY_API_PATH}/releases"


class Release(TypedDict):
    id: int
    tag_name: str
    draft: bool
    html_url: str


class Asset(TypedDict):
    id: int
    name: str
    state: str
    size: int


def gh(*args: str, token: Optional[str] = None) -> str:
    env = {**os.environ, "GH_TOKEN": token} if token is not None else None
    result = subprocess.run(["gh", *args], check=True, capture_output=True, encoding="utf-8", env=env)
    return result.stdout.strip()


def require_immutable_releases(settings_token: str) -> None:
    if not settings_token:
        raise ValueError("Set the RELEASE_SETTINGS_TOKEN secret with read access to repository administration.")
    try:
        settings = json.loads(gh("api", f"{REPOSITORY_API_PATH}/immutable-releases", token=settings_token))
    except subprocess.CalledProcessError as error:
        raise ValueError(
            "Could not verify immutable releases. Enable the repository setting and check RELEASE_SETTINGS_TOKEN."
        ) from error
    if settings.get("enabled") is not True:
        raise ValueError("Enable immutable releases in the repository settings before preparing a draft.")


def find_draft(tag: str) -> Optional[Release]:
    pages = json.loads(gh("api", f"{RELEASES_API_PATH}?per_page=100", "--paginate", "--slurp"))
    matches = [release for page in pages for release in page if release["tag_name"] == tag]
    if any(not release["draft"] for release in matches):
        raise ValueError(f"A published release already exists for {tag}.")
    if len(matches) > 1:
        raise ValueError(f"Multiple drafts exist for {tag}. Resolve the duplicate drafts before retrying.")
    return matches[0] if matches else None


def verify_tag(tag: str, commit: str) -> bool:
    ref_name = f"refs/tags/{tag}"
    refs = json.loads(gh("api", f"{REPOSITORY_API_PATH}/git/matching-refs/tags/{tag}"))
    ref = next((ref for ref in refs if ref["ref"] == ref_name), None)
    if ref is None:
        return False
    target = ref["object"]
    while target["type"] == "tag":
        target = json.loads(gh("api", f"{REPOSITORY_API_PATH}/git/tags/{target['sha']}"))["object"]
    if target["type"] != "commit" or target["sha"] != commit:
        raise ValueError(
            f"Tag {tag} points to {target['sha']}, expected build commit {commit}. "
            "Resolve the tag conflict before retrying."
        )
    return True


def require_current_draft(release_path: str, tag: str, commit: str) -> Release:
    if not verify_tag(tag, commit):
        raise ValueError(f"Tag {tag} disappeared during preparation. Check the tag before retrying.")
    release: Release = json.loads(gh("api", release_path))
    if release["tag_name"] != tag or not release["draft"]:
        raise ValueError(f"The release for {tag} changed or was published during preparation.")
    return release


def list_assets(release_path: str) -> list[Asset]:
    pages = json.loads(gh("api", f"{release_path}/assets?per_page=100", "--paginate", "--slurp"))
    return [asset for page in pages for asset in page]


def prepare_draft(tag: str, commit: str, verified_assets: Sequence[Path], settings_token: str) -> str:
    """Replace the managed files with the complete, locally verified asset set."""
    draft = find_draft(tag)
    # GitHub must reject asset writes if the owner publishes after our last draft check.
    require_immutable_releases(settings_token)
    if not verify_tag(tag, commit):
        if draft is not None or find_draft(tag) is not None:
            raise ValueError(f"Draft {tag} has no Git tag. Restore a tag pointing to {commit} before retrying.")
        # Reserve the build commit with a create-only ref.
        ref_name = f"refs/tags/{tag}"
        gh("api", f"{REPOSITORY_API_PATH}/git/refs", "--method", "POST", "-f", f"ref={ref_name}", "-f", f"sha={commit}")
    if draft is None:
        draft = find_draft(tag)
    if draft is None:
        if not verify_tag(tag, commit):
            raise ValueError(f"Tag {tag} disappeared during preparation. Check the tag before retrying.")
        draft = json.loads(gh(
            "api", RELEASES_API_PATH, "--method", "POST",
            "-f", f"tag_name={tag}", "-f", f"target_commitish={commit}",
            "-F", "draft=true", "-F", "generate_release_notes=true", "-f", "make_latest=false",
        ))

    release_id = draft["id"]
    release_path = f"{RELEASES_API_PATH}/{release_id}"
    names = {path.name for path in verified_assets}
    old_assets = [asset for asset in list_assets(release_path) if asset["name"] in names]
    # Remove checksums first so an interruption cannot pair a new archive with an old checksum.
    for asset in sorted(old_assets, key=lambda asset: not asset["name"].endswith(".sha256")):
        require_current_draft(release_path, tag, commit)
        gh("api", f"{RELEASES_API_PATH}/assets/{asset['id']}", "--method", "DELETE")

    expected_uploads = {}
    for path in sorted(verified_assets, key=lambda path: path.name.endswith(".sha256")):
        size = path.stat().st_size
        url = f"https://uploads.github.com/{release_path}/assets?name={quote(path.name, safe='')}"
        print(f"Uploading {path.name} to the draft for {tag}.")
        require_current_draft(release_path, tag, commit)
        uploaded: Asset = json.loads(gh(
            "api", url, "--method", "POST", "--input", str(path),
            "-H", "Content-Type: application/octet-stream", "-H", f"Content-Length: {size}",
        ))
        if uploaded["name"] != path.name or uploaded["state"] != "uploaded" or uploaded["size"] != size:
            raise ValueError(f"GitHub did not confirm a complete upload of {path.name}.")
        expected_uploads[path.name] = (uploaded["id"], size)

    current_assets = [asset for asset in list_assets(release_path) if asset["name"] in names]
    confirmed = {
        asset["name"]: (asset["id"], asset["size"]) for asset in current_assets if asset["state"] == "uploaded"
    }
    if len(current_assets) != len(verified_assets) or confirmed != expected_uploads:
        raise ValueError(f"The complete asset set for {tag} could not be confirmed on GitHub.")
    return require_current_draft(release_path, tag, commit)["html_url"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare a Gameface release draft from all required release assets.")
    parser.add_argument("tag")
    parser.add_argument("commit")
    parser.add_argument("assets", type=Path)
    args = parser.parse_args()
    settings_token = os.environ.pop("RELEASE_SETTINGS_TOKEN", "")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        parser.error("GITHUB_STEP_SUMMARY must be set")
    try:
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            assets = collect_release_assets(args.assets, args.tag, args.commit)
            url = prepare_draft(args.tag, args.commit, assets, settings_token)
            print(f"Prepared release draft for {args.tag}: {url}")
            summary.write(f"### [Release draft {args.tag}]({url})\n\n")
            summary.write(f"Build commit `{args.commit}`\n\n")
            for asset in assets:
                summary.write(f"- `{asset.name}`\n")
    except subprocess.CalledProcessError as error:
        print(f"::error::GitHub CLI failed: {error.stderr.strip()}")
    except (OSError, ValueError) as error:
        print(f"::error::{error}")
    else:
        return
    print(
        "Publish only after a successful release preparation. "
        "To retry preparation of a draft, resolve the reported error and rerun the workflow."
    )
    raise SystemExit(1)


if __name__ == "__main__":
    main()
