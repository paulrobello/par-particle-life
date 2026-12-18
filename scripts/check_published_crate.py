#!/usr/bin/env python3
"""Fail the release when the crate's version is on crates.io and the package differs from it.

`cargo publish` refuses a version that already exists, so a tree that moved on
without a version bump used to skip the publish step and exit green (release.yml
even replaced the GitHub release binaries at that version) while crates.io kept
the old content: par-particle-life 0.3.0 was published on 2026-05-04 and the
checkout moved on for seven months at the same version. Neither CI nor
`cargo publish --dry-run` sees this, because both build the checkout instead of
comparing the package with the registry.

One version is in one of three states:

- NEW: crates.io does not hold it. Nothing to compare, the publish creates it.
- IDENTICAL: crates.io holds it and the packaged files equal the published
  package. The publish is skipped.
- STALE: crates.io holds it and a file differs. The release must bump the
  version first.

Any other answer from crates.io, a failed cargo command or a network error
aborts the check: failing to reach crates.io must never read as a version that
does not exist.

When GITHUB_OUTPUT is set, `exists=true` is written for IDENTICAL and
`exists=false` for NEW, for the workflow's publish and skip steps.

Exits 0 for NEW and IDENTICAL, 1 for STALE, 2 when cargo or the network
failed. Python 3 standard library only.
"""

from __future__ import annotations

import http.client
import io
import json
import os
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VERSION_URL = "https://crates.io/api/v1/crates/{name}/{version}"
CRATE_URL = "https://static.crates.io/crates/{name}/{name}-{version}.crate"
# crates.io rejects a request without a User-Agent.
USER_AGENT = "par-particle-life-release-check"
TIMEOUT_SECONDS = 60
# Cargo writes these into every package, and none of them says whether the
# crate changed: the vcs info names the packaged commit, the lockfile records
# the publisher's dependency resolution, and Cargo.toml.orig is what the
# compared, normalized Cargo.toml is generated from.
IGNORED_FILES = frozenset({"Cargo.lock", "Cargo.toml.orig", ".cargo_vcs_info.json"})


class ToolFailure(RuntimeError):
    """A cargo or network failure that says nothing about the crate."""


def fetch(url: str) -> bytes | None:
    """The body at url, or None when it answers 404."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise ToolFailure(f"crates.io answered HTTP {error.code} for {url}") from error
    except (OSError, http.client.HTTPException) as error:
        raise ToolFailure(f"could not reach {url}: {error}") from error


def run_cargo(args: list[str]) -> str:
    """Run cargo from the repository root and return its output; a failure raises with it attached."""
    try:
        result = subprocess.run(
            ["cargo", *args], cwd=REPO_ROOT, capture_output=True, encoding="utf-8", check=False
        )
    except FileNotFoundError as error:
        raise ToolFailure("cargo not found on PATH") from error
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise ToolFailure(f"`cargo {' '.join(args)}` exited {result.returncode}:\n{output}")
    return output


def package_identity() -> tuple[str, str, Path]:
    """(name, version, target directory) of the one package in this repository."""
    metadata = json.loads(run_cargo(["metadata", "--no-deps", "--format-version", "1"]))
    packages = metadata["packages"]
    if len(packages) != 1:
        names = ", ".join(package["name"] for package in packages)
        raise ToolFailure(f"expected one package in the repository, found {len(packages)}: {names}")
    package = packages[0]
    return package["name"], package["version"], Path(metadata["target_directory"])


def crate_files(data: bytes) -> dict[str, bytes]:
    """Relative path -> content for every compared file in a .crate tarball."""
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            parts = member.name.split("/", 1)
            if len(parts) != 2 or parts[1] in IGNORED_FILES:
                continue
            stream = tar.extractfile(member)
            assert stream is not None  # every isfile() member carries a stream
            files[parts[1]] = stream.read()
    return files


def classify(name: str, version: str, target_dir: Path) -> tuple[str, list[str]]:
    """(state, report lines) for the crate at this version."""
    label = f"{name} {version}"
    if fetch(VERSION_URL.format(name=name, version=version)) is None:
        return "NEW", [f"{label}: NEW (not on crates.io; the publish step creates it)"]

    published_crate = fetch(CRATE_URL.format(name=name, version=version))
    if published_crate is None:
        raise ToolFailure(f"crates.io lists {label} but holds no package for it")

    run_cargo(["package", "--no-verify", "--allow-dirty", "--locked"])
    crate = target_dir / "package" / f"{name}-{version}.crate"
    packaged = crate_files(crate.read_bytes())
    published = crate_files(published_crate)
    differing = sorted(
        path
        for path in packaged.keys() | published.keys()
        if packaged.get(path) != published.get(path)
    )
    if not differing:
        return "IDENTICAL", [f"{label}: IDENTICAL to crates.io (the publish step is skipped)"]

    lines = [
        f"{label}: STALE (the version is on crates.io and {len(differing)} packaged file(s) differ; "
        "bump the version before releasing):"
    ]
    for path in differing:
        if path not in published:
            lines.append(f"  {path} (only in the packaged crate)")
        elif path not in packaged:
            lines.append(f"  {path} (only in the published crate)")
        else:
            lines.append(f"  {path} (content differs)")
    return "STALE", lines


def main() -> int:
    try:
        state, report = classify(*package_identity())
    except (ToolFailure, OSError, tarfile.TarError, ValueError, KeyError) as failure:
        print(f"error: {failure}", file=sys.stderr)
        return 2

    print("\n".join(report))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"exists={'true' if state == 'IDENTICAL' else 'false'}\n")
    return 1 if state == "STALE" else 0


if __name__ == "__main__":
    sys.exit(main())
