from __future__ import annotations

import argparse
from pathlib import Path

from .images import read_bgr, write_bgr


def _fit_size(width: int, height: int, max_width: int, max_height: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        raise ValueError("Source image dimensions must be positive")
    if max_width <= 0 or max_height <= 0:
        raise ValueError("Thumbnail dimensions must be positive")
    scale = min(max_width / float(width), max_height / float(height), 1.0)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tihulu-thumbnail",
        description="Decode a supported Tihulu image, including RAW, and write a bounded JPEG thumbnail.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--max-width", type=int, default=320)
    parser.add_argument("--max-height", type=int, default=240)
    parser.add_argument("--jpeg-quality", type=int, default=82)
    args = parser.parse_args(argv)

    image = read_bgr(args.source)
    height, width = image.shape[:2]
    target = _fit_size(width, height, args.max_width, args.max_height)
    if target != (width, height):
        import cv2

        image = cv2.resize(image, target, interpolation=cv2.INTER_AREA)
    output = args.output
    if output.suffix.lower() not in {".jpg", ".jpeg"}:
        output = output.with_suffix(".jpg")
    write_bgr(output, image, jpeg_quality=max(1, min(int(args.jpeg_quality), 100)))
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
