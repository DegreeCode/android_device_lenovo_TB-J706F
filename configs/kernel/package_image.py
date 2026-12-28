#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fit the ROW boot v2 layout using the kernel's Phase 4 packager."""
from pathlib import Path
import argparse
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.image.name != "Image.gz" or args.output.resolve() in {
            args.image.resolve(), args.image.with_name("Image").resolve()}:
        parser.error("Expected a distinct output for the Kbuild Image.gz")
    sys.path.insert(0, str(args.kit.resolve(strict=True)))
    from phase4 import package_image

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as directory:
        target = Path(directory) / "Image.gz"
        package_image(args.image.parent, target)
        target.replace(args.output)


if __name__ == "__main__":
    main()
