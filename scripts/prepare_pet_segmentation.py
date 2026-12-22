#!/usr/bin/env python3
"""Prepare small licensed Oxford-IIIT Pet packs from already downloaded files."""
import argparse
import csv
import io
import json
from pathlib import Path
import random
import re
import zipfile

from PIL import Image

SOURCE = "https://www.robots.ox.ac.uk/~vgg/data/pets/"
IMAGE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,99}\Z")
# Verified from annotations/README inside the official release archive.
TRIMAP = [0] * 256
TRIMAP[1], TRIMAP[2], TRIMAP[3] = 1, 0, 255


def ids(root, split, count, seed):
    candidates = [line.split()[0] for line in (root / "annotations" / f"{split}.txt").read_text().splitlines()
                  if line.strip() and not line.startswith("#")]
    if len(set(candidates)) != len(candidates) or not all(map(IMAGE_NAME.fullmatch, candidates)):
        raise ValueError(f"Unexpected image IDs in {split}.txt")
    random.Random(seed).shuffle(candidates)
    return candidates[:count]


def pack(root, destination, identifiers):
    limit = 10 * 1024 * 1024
    buffer = io.BytesIO()
    manifest = io.StringIO(newline="")
    writer = csv.writer(manifest); writer.writerow(["filename", "mask"])
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in identifiers:
            with Image.open(root / "images" / f"{name}.jpg") as source, Image.open(root / "annotations" / "trimaps" / f"{name}.png") as truth:
                if source.size != truth.size or truth.mode not in {"P", "L"}:
                    raise ValueError(f"Unexpected original pair dimensions/mode: {name}")
                original = source.convert("RGB").resize((128, 128), Image.Resampling.BILINEAR)
                indices = truth.resize((128, 128), Image.Resampling.NEAREST)
                if not set(indices.tobytes()) <= {1, 2, 3}:
                    raise ValueError(f"Unexpected trimap pixel IDs: {name}")
                mask = Image.frombytes("L", indices.size, indices.tobytes().translate(bytes(TRIMAP)))
                pair = [f"images/{name}.jpg", f"masks/{name}.png"]
                for path, item, format in zip(pair, (original, mask), ("JPEG", "PNG"), strict=True):
                    stream = io.BytesIO(); item.save(stream, format=format); archive.writestr(path, stream.getvalue())
                if buffer.tell() >= limit:
                    raise ValueError("10 MiB exceeded; reduce --train or --test")
                writer.writerow(pair)
        archive.writestr("pairs.csv", manifest.getvalue())
    if buffer.tell() > limit:
        raise ValueError("10 MiB exceeded")
    with destination.open("xb") as output:
        output.write(buffer.getvalue())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing images/ and annotations/")
    parser.add_argument("output", type=Path, help="New output directory (do not overwrite existing packs)")
    parser.add_argument("--train", type=int, default=192)
    parser.add_argument("--test", type=int, default=48)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not (2 <= args.train <= 800 and 2 <= args.test <= 800):
        parser.error("Each split must contain 2–800 pairs")
    train = ids(args.source, "trainval", args.train, args.seed)
    test = ids(args.source, "test", args.test, args.seed)
    if len(train) != args.train or len(test) != args.test or set(train) & set(test):
        parser.error("Could not obtain disjoint requested subsets")
    args.output.mkdir(parents=True, exist_ok=False)
    pack(args.source, args.output / "pet-trainval.zip", train)
    pack(args.source, args.output / "pet-independent-test.zip", test)
    (args.output / "source.json").write_text(json.dumps({"source": SOURCE, "seed": args.seed,
        "authors": "Parkhi, Vedaldi, Zisserman, Jawahar", "trainval_ids": train, "test_ids": test,
        "license_note": f"See current source page and bundled original README: {SOURCE}",
        "pixel_mapping": {"foreground 1": 1, "background 2": 0, "unclassified 3": 255}},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
