#!/usr/bin/env python3
"""Print the release approval command after checking the version locally."""
import argparse
import json
import shlex
from pathlib import Path

from check_site import VERSION, check_version, parse_approvals, sha256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", type=Path, help="published version folder, e.g. site/v1.0")
    parser.add_argument("--existing", default="{}", help="current APPROVED_VERSIONS JSON, if set")
    args = parser.parse_args()
    version = args.version
    if not VERSION.fullmatch(version.name) or not version.is_dir() or version.is_symlink():
        parser.error("expected a version directory named vX.Y")
    try:
        approved = parse_approvals(args.existing)
    except ValueError as exc:
        parser.error(str(exc))
    errors = []
    check_version(version, published=True, errors=errors)
    if errors:
        parser.exit(1, "\n".join(errors) + "\n")
    digest = sha256(version / "SHA256SUMS")
    if version.name in approved and approved[version.name] != digest:
        parser.error("this version already has a different approved digest")
    approved[version.name] = digest
    print(f"{version.name}: {digest}")
    print(shlex.join(["gh", "variable", "set", "APPROVED_VERSIONS", "--repo",
                      "FilipZawadka/global-reach-map", "--body", json.dumps(approved, sort_keys=True)]))


if __name__ == "__main__":
    main()
