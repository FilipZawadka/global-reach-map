#!/usr/bin/env python3
"""Assemble the public site from the current map and redirects for retired versions."""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

from check_site import VERSION


REDIRECT = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Global reach map</title>
  <script>location.replace({target} + location.search + location.hash);</script>
  <meta http-equiv="refresh" content="0; url={fallback}">
</head>
<body><p><a href="{fallback}">Open the latest map</a></p></body>
</html>
"""


def write_redirect(folder: Path, target: str) -> None:
    folder.mkdir(parents=True)
    (folder / "index.html").write_text(
        REDIRECT.format(target=json.dumps(target), fallback=target), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="checked site folder in the Git repository")
    parser.add_argument("out", type=Path, help="new folder to upload to GitHub Pages")
    args = parser.parse_args()
    current = json.loads((args.site / "current.json").read_text(encoding="utf-8"))
    latest = current.get("latest") if isinstance(current, dict) else None
    if not isinstance(latest, str) or not VERSION.fullmatch(latest):
        parser.error("current.json must name the current version")
    tags = subprocess.check_output(
        ["git", "-C", str(args.site.resolve().parent), "tag", "--list", "site-v*"], text=True
    ).splitlines()
    retired = [tag.removeprefix("site-") for tag in tags if tag != f"site-{latest}"]
    if any(not VERSION.fullmatch(version) for version in retired):
        parser.error("a published site tag is not a version name")

    args.out.mkdir(parents=True)
    for name in ("index.html", "404.html", "current.json"):
        shutil.copy2(args.site / name, args.out / name)
    shutil.copytree(args.site / latest, args.out / latest)
    for version in retired:
        write_redirect(args.out / version, "../")
    write_redirect(args.out / "_test" / "v0.0", "../../")
    print(f"Prepared {latest} with {len(retired)} retired version redirects and the former demo redirect.")


if __name__ == "__main__":
    main()
