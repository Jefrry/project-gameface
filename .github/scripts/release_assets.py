from pathlib import Path
from typing import Sequence
from zipfile import BadZipFile, ZipFile
import zlib

from release_archive import ARCHIVE_NAME, verify_checksum, verify_release
from release_targets import RELEASE_TARGETS, ReleaseTarget, required_archive_names


BUILD_INFO = "build-info.txt"


def require_entries(directory: Path, expected: set[str]) -> None:
    actual = {entry.name for entry in directory.iterdir()} if directory.is_dir() else set()
    if actual != expected:
        raise ValueError(
            f"Unexpected release asset set in {directory}: "
            f"missing {sorted(expected - actual)}, unexpected {sorted(actual - expected)}"
        )


def verify_artifact(archive: Path) -> None:
    if archive.name == ARCHIVE_NAME:
        verify_release(archive)
        return

    # Other target jobs must verify their own application layout before uploading.
    try:
        with ZipFile(archive) as bundle:
            if not any(entry.file_size for entry in bundle.infolist() if not entry.is_dir()):
                raise ValueError(f"Empty release archive: {archive}")
            damaged = bundle.testzip()
            if damaged is not None:
                raise ValueError(f"Damaged archive member in {archive}: {damaged}")
    except (BadZipFile, NotImplementedError, RuntimeError, zlib.error) as error:
        raise ValueError(f"Cannot read {archive}: {error}") from error
    verify_checksum(archive)


def collect_release_assets(
    root: Path, tag: str, commit: str, targets: Sequence[ReleaseTarget] = RELEASE_TARGETS
) -> list[Path]:
    names = required_archive_names(targets)
    # download-artifact v5 extracts a single download directly into its destination.
    if len(names) == 1 and (root / BUILD_INFO).is_file():
        archives = {root: names[0]}
    else:
        archives = {root / f"{name}-{tag}-{commit}": name for name in names}
        require_entries(root, {directory.name for directory in archives})

    assets = []
    for directory, name in archives.items():
        checksum_name = f"{name}.sha256"
        require_entries(directory, {name, checksum_name, BUILD_INFO})
        if (directory / BUILD_INFO).read_text(encoding="ascii").splitlines() != [tag, commit]:
            raise ValueError(f"Expected build metadata for {name} to match {tag} at {commit}")
        archive = directory / name
        verify_artifact(archive)
        assets.extend((archive, directory / checksum_name))
    return assets
