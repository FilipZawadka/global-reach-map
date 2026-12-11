#!/usr/bin/env python3
"""Check the site folder before it is published (run by the Pages workflow; standard library only).

    python3 build/check_site.py site

Fails when:
- ``site/`` holds anything other than ``index.html``, ``404.html``, ``current.json``, version folders ``vX.Y/`` and
  ``_test/``;
- (with ``--repo``) a map data file (``clusters.json``, ``*.pmtiles``) is tracked outside ``site/``;
- ``_test/`` holds anything other than synthetic version folders;
- a file or folder name starts with a dot (the Pages upload leaves those out);
- ``current.json`` is not a JSON object naming an existing published version as ``latest``;
- a version folder lacks a required file or ``SHA256SUMS``, contains a symbolic link, has a file that
  ``SHA256SUMS`` does not list (or the reverse), or a file whose checksum differs;
- a published version (``site/vX.Y/``) was built from a practice or synthetic release, or from a
  test-licence release without an explicit point-only publication scope;
- a test folder holds data that is not synthetic.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

VERSION = re.compile(r"^v\d+(\.\d+)*$")
REQUIRED = ("index.html", "app.js", "style.css", "meta.json", "SHA256SUMS", "data/clusters.json",
            "data/README.txt", "vendor/maplibre-gl.js", "vendor/maplibre-gl.css", "vendor/LICENSE.maplibre-gl.txt")
LEGACY_FILES = ("data/outlines.pmtiles", "vendor/pmtiles.js", "vendor/LICENSE.pmtiles.txt")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(folder: Path, errors: list[str]) -> set[str]:
    files = set()
    for root, dirs, names in os.walk(folder, followlinks=False):
        for name in dirs + names:
            p = Path(root) / name
            if p.is_symlink():
                errors.append(f"{p}: symbolic link")
            if name.startswith("."):
                errors.append(f"{p}: hidden name (the Pages upload leaves it out)")
        for name in names:
            p = Path(root) / name
            if p.is_file() and not p.is_symlink():
                files.add(p.relative_to(folder).as_posix())
    return files


def check_version(folder: Path, published: bool, errors: list[str]) -> None:
    files = inventory(folder, errors)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8")) if "meta.json" in files else {}
    simplified = meta.get("format") == "global-reach-farms/1"
    required = REQUIRED if simplified else REQUIRED + LEGACY_FILES
    if simplified:
        for extra in sorted(files - set(required)):
            errors.append(f"{folder}/{extra}: unexpected file in a point-only map")
        if "data/clusters.json" in files:
            payload = json.loads((folder / "data/clusters.json").read_text(encoding="utf-8"))
            points = payload.get("points") if isinstance(payload, dict) else None
            if (not isinstance(points, list) or set(payload) != {"format", "points"}
                    or payload["format"] != meta["format"] or len(points) != meta.get("count")):
                errors.append(f"{folder}/data/clusters.json: invalid point payload")
            else:
                for point in points:
                    if (not isinstance(point, list) or len(point) != 3
                            or type(point[0]) not in (int, float) or not -180 <= point[0] <= 180
                            or type(point[1]) not in (int, float) or not -90 <= point[1] <= 90
                            or point[2] not in ("poultry", "pigs", "cattle")):
                        errors.append(f"{folder}/data/clusters.json: a row is not a coordinate and farm type")
                        break
    for need in required:
        if need not in files:
            errors.append(f"{folder}: {need} is missing")
    if "SHA256SUMS" not in files:
        return
    listed = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not m or m.group(2).startswith("/") or ".." in m.group(2).split("/"):
            errors.append(f"{folder}/SHA256SUMS: bad line {line!r}")
            continue
        if m.group(2) in listed:
            errors.append(f"{folder}/SHA256SUMS: {m.group(2)} listed twice")
        listed[m.group(2)] = m.group(1)
    on_disk = files - {"SHA256SUMS"}
    for extra in sorted(on_disk - set(listed)):
        errors.append(f"{folder}/{extra}: not listed in SHA256SUMS")
    for gone in sorted(set(listed) - on_disk):
        errors.append(f"{folder}/{gone}: listed in SHA256SUMS but missing")
    for rel in sorted(on_disk & set(listed)):
        if sha256(folder / rel) != listed[rel]:
            errors.append(f"{folder}/{rel}: checksum differs from SHA256SUMS")
    if "meta.json" in files:
        release = meta.get("release") or {}
        test = release.get("test_licence_decision")
        point_subset = (simplified and test is True and release.get("publication_scope") == "farm-points"
                        and re.fullmatch(r"[a-f0-9]{64}", release.get("csv_sha256") or ""))
        if published and (meta.get("practice") is not False or meta.get("synthetic") is not False
                          or (test is not False and not point_subset)):
            errors.append(f"{folder}: a published version needs a final release or an approved point-only subset")
        if not published and meta.get("synthetic") is not True:
            errors.append(f"{folder}: only synthetic test data may be in site/_test/")
        if meta.get("version") != folder.name:
            errors.append(f"{folder}: meta.json says version {meta.get('version')!r}")


def main(site: Path, repo: Path | None = None, approved: dict[str, str] | None = None) -> int:
    errors: list[str] = []
    if repo is not None:
        import subprocess
        tracked = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
        for f in tracked:
            if (f.endswith(".pmtiles") or f.endswith("clusters.json") or f.endswith("clusters.csv")
                    or f.endswith("clusters.parquet")) and not f.startswith("site/"):
                errors.append(f"{f}: map or release data outside site/")
    if not site.is_dir():
        print(f"{site} is not a folder", file=sys.stderr)
        return 2
    for entry in sorted(site.iterdir()):
        if entry.is_symlink():
            errors.append(f"{entry}: symbolic link")
        elif entry.name.startswith("."):
            errors.append(f"{entry}: hidden name (the Pages upload leaves it out)")
        elif entry.name in ("index.html", "404.html", "current.json") and entry.is_file():
            continue
        elif entry.name == "_test" and entry.is_dir():
            for sub in sorted(entry.iterdir()):
                if sub.is_dir() and not sub.is_symlink() and VERSION.match(sub.name):
                    check_version(sub, published=False, errors=errors)
                else:
                    errors.append(f"{sub}: not allowed in site/_test/")
        elif entry.is_dir() and VERSION.match(entry.name):
            check_version(entry, published=True, errors=errors)
            if approved is not None:
                manifest = entry / "SHA256SUMS"
                expected = approved.get(entry.name)
                if expected is None:
                    errors.append(f"{entry}: no approval for this version")
                elif manifest.is_file() and not manifest.is_symlink() and sha256(manifest) != expected:
                    errors.append(f"{entry}: SHA256SUMS differs from the approved digest")
        else:
            errors.append(f"{entry}: not allowed in site/")
    if not (site / "index.html").is_file():
        errors.append(f"{site}/index.html is missing")
    current = site / "current.json"
    if current.is_file() and not current.is_symlink():
        try:
            cur = json.loads(current.read_text(encoding="utf-8"))
        except ValueError as e:
            cur = None
            errors.append(f"{current}: not valid JSON ({e})")
        if cur is not None:
            latest = cur.get("latest") if isinstance(cur, dict) else None
            if not isinstance(cur, dict) or not isinstance(latest, str) or not VERSION.match(latest) \
                    or not (site / latest).is_dir():
                errors.append(f"{current}: 'latest' must name a published version folder of site/")
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    versions = sorted(p.name for p in site.iterdir() if p.is_dir() and VERSION.match(p.name))
    tests = sorted(p.name for p in (site / "_test").iterdir()) if (site / "_test").is_dir() else []
    print(f"{site}: {len(errors)} error(s); published versions {versions or 'none'}; test versions {tests or 'none'}")
    return 1 if errors else 0


def parse_approvals(raw: str) -> dict[str, str]:
    def unique_keys(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("duplicate key in approval list")
        return values

    approved = json.loads(raw, object_pairs_hook=unique_keys)
    if not isinstance(approved, dict) or any(
        not VERSION.fullmatch(version) or not isinstance(digest, str)
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
        for version, digest in approved.items()
    ):
        raise ValueError("expected a JSON object mapping version names to lowercase SHA-256 digests")
    return approved


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, nargs="?", default=Path("site"))
    parser.add_argument("--repo", action="store_true")
    parser.add_argument("--approved", metavar="JSON", help="require an approved manifest digest for every release")
    args = parser.parse_args()
    try:
        approved = parse_approvals(args.approved) if args.approved is not None else None
    except ValueError as exc:
        parser.error(f"invalid approval list ({exc})")
    sys.exit(main(args.site, Path(".") if args.repo else None, approved))
