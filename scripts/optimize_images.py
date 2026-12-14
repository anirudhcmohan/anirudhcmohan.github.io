#!/usr/bin/env python3
"""Generate responsive 1x (592px) and 2x (1184px) WebP variants and report byte savings.

Usage:
  python3 scripts/optimize_images.py
  python3 scripts/optimize_images.py --avatar-source /path/to/avatar.jpg
  python3 scripts/optimize_images.py --report-only
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from PIL import Image, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent

WIDTH_1X = 592
WIDTH_2X = 1184
WEBP_QUALITY = 82
WEBP_METHOD = 6
AVATAR_SIZE = 128
AVATAR_JPEG_QUALITY = 85

# Baseline byte total prior to deduplication and WebP conversion (3,467,468 bytes).
HISTORICAL_BASELINE_BYTES = 3_467_468

# Published pages and their local source images (in document order).
PAGE_IMAGES: dict[str, list[str]] = {
    "posters.html": [
        "images/posters/poster_pale_blue_dot.png",
        "images/posters/poster_cascais.png",
        "images/posters/poster_inner_life.png",
    ],
    "writings/five-days-at-sundance.html": [
        "writings/writings-images/five-days-at-sundance/park_city_1.jpg",
        "writings/writings-images/five-days-at-sundance/park_city_2.jpg",
        "writings/writings-images/five-days-at-sundance/park_city_3.jpg",
    ],
    "writings/making-posters.html": [
        "writings/writings-images/making-posters/mood-board-1.jpg",
        "writings/writings-images/making-posters/mood-board-2.jpg",
        "writings/writings-images/making-posters/mood-board-3.jpg",
        "images/posters/poster_pale_blue_dot.png",
        "writings/writings-images/making-posters/mounted_poster.png",
    ],
}


@dataclass
class VariantInfo:
    path: Path
    width: int
    height: int
    size_bytes: int


@dataclass
class ImageReport:
    source: Path
    orig_width: int
    orig_height: int
    orig_bytes: int
    variants: list[VariantInfo]

    @property
    def largest_webp(self) -> VariantInfo:
        return max(self.variants, key=lambda v: v.width)

    @property
    def smallest_webp(self) -> VariantInfo:
        return min(self.variants, key=lambda v: v.width)


def target_widths_for(orig_width: int) -> list[int]:
    """Return sorted unique target widths capped at 1x (592px) and 2x (1184px).

    Original dimensions are kept when an image is already narrower than 1184px;
    images narrower than 592px are never upscaled.
    """
    if orig_width <= WIDTH_1X:
        return [orig_width]
    if orig_width <= WIDTH_2X:
        return [WIDTH_1X, orig_width]
    return [WIDTH_1X, WIDTH_2X]


def variant_path_for(source: Path, target_width: int) -> Path:
    return source.with_name(f"{source.stem}-{target_width}w.webp")


def generate_variants(source: Path, write: bool = True) -> ImageReport:
    orig_bytes = source.stat().st_size
    with Image.open(source) as raw:
        img = ImageOps.exif_transpose(raw)
        orig_w, orig_h = img.size
        variants: list[VariantInfo] = []
        for target_w in target_widths_for(orig_w):
            target_h = round(orig_h * target_w / orig_w) if target_w < orig_w else orig_h
            out_path = variant_path_for(source, target_w)
            if write:
                resized = (
                    img.resize((target_w, target_h), Image.Resampling.LANCZOS)
                    if target_w < orig_w
                    else img
                )
                resized.save(
                    out_path,
                    format="WEBP",
                    quality=WEBP_QUALITY,
                    method=WEBP_METHOD,
                )
            if not out_path.exists():
                raise FileNotFoundError(f"Expected variant not found: {out_path}")
            variants.append(
                VariantInfo(
                    path=out_path,
                    width=target_w,
                    height=target_h,
                    size_bytes=out_path.stat().st_size,
                )
            )
    return ImageReport(
        source=source,
        orig_width=orig_w,
        orig_height=orig_h,
        orig_bytes=orig_bytes,
        variants=variants,
    )


def generate_avatar(avatar_source: Path) -> tuple[Path, Path]:
    webp_out = REPO_ROOT / "images" / "avatar-128.webp"
    jpg_out = REPO_ROOT / "images" / "avatar-128.jpg"
    with Image.open(avatar_source) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        resized = img.resize((AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS)
        resized.save(webp_out, format="WEBP", quality=WEBP_QUALITY, method=WEBP_METHOD)
        resized.save(jpg_out, format="JPEG", quality=AVATAR_JPEG_QUALITY, optimize=True)
    return webp_out, jpg_out


def format_pct(before: int, after: int) -> str:
    if before == 0:
        return "0.0%"
    return f"{(after - before) / before * 100:.1f}%"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Pre-generate responsive WebP variants and report byte totals."
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Report before/after byte totals without rewriting WebP files.",
    )
    parser.add_argument(
        "--avatar-source",
        type=Path,
        default=None,
        help="Optional source image path to regenerate images/avatar-128.{webp,jpg}.",
    )
    parser.add_argument(
        "extra_images",
        nargs="*",
        type=Path,
        help="Optional additional image paths to generate 1x/2x WebP variants for.",
    )
    args = parser.parse_args()

    if args.avatar_source is not None:
        webp_out, jpg_out = generate_avatar(args.avatar_source)
        print(
            f"Generated avatar: {webp_out.relative_to(REPO_ROOT)} "
            f"({webp_out.stat().st_size:,} B), "
            f"{jpg_out.relative_to(REPO_ROOT)} ({jpg_out.stat().st_size:,} B)"
        )

    reports: dict[str, ImageReport] = {}
    for img_list in PAGE_IMAGES.values():
        for rel in img_list:
            if rel not in reports:
                reports[rel] = generate_variants(REPO_ROOT / rel, write=not args.report_only)

    for extra in args.extra_images:
        full = extra if extra.is_absolute() else (REPO_ROOT / extra)
        rep = generate_variants(full, write=not args.report_only)
        variants_desc = ", ".join(
            f"{v.width}x{v.height} ({v.size_bytes:,} B)" for v in rep.variants
        )
        print(f"Extra image {full}: {rep.orig_bytes:,} B -> {variants_desc}")

    print("\n=== Per-Page Image Payload Report ===")
    for page, img_list in PAGE_IMAGES.items():
        page_orig = sum(reports[rel].orig_bytes for rel in img_list)
        page_2x = sum(reports[rel].largest_webp.size_bytes for rel in img_list)
        page_1x = sum(reports[rel].smallest_webp.size_bytes for rel in img_list)
        print(f"\n{page}:")
        for rel in img_list:
            rep = reports[rel]
            v_str = ", ".join(
                f"{v.path.name} ({v.width}x{v.height}, {v.size_bytes:,} B)"
                for v in rep.variants
            )
            print(f"  - {rel} ({rep.orig_width}x{rep.orig_height}, {rep.orig_bytes:,} B) -> {v_str}")
        print(
            f"  Page total: {page_orig:,} B -> 2x WebP {page_2x:,} B "
            f"({format_pct(page_orig, page_2x)}) | 1x WebP {page_1x:,} B "
            f"({format_pct(page_orig, page_1x)})"
        )

    unique_2x = sum(r.largest_webp.size_bytes for r in reports.values())
    unique_1x = sum(r.smallest_webp.size_bytes for r in reports.values())
    print("\n=== Deduplicated Total Across All Three Pages ===")
    print(f"Baseline (pre-optimization, 11 images): {HISTORICAL_BASELINE_BYTES:,} B")
    print(
        f"Deduplicated 2x WebP (10 unique images): {unique_2x:,} B "
        f"({format_pct(HISTORICAL_BASELINE_BYTES, unique_2x)}, "
        f"saved {HISTORICAL_BASELINE_BYTES - unique_2x:,} B)"
    )
    print(
        f"Deduplicated 1x WebP (10 unique images): {unique_1x:,} B "
        f"({format_pct(HISTORICAL_BASELINE_BYTES, unique_1x)}, "
        f"saved {HISTORICAL_BASELINE_BYTES - unique_1x:,} B)"
    )

    avatar_webp = REPO_ROOT / "images" / "avatar-128.webp"
    avatar_jpg = REPO_ROOT / "images" / "avatar-128.jpg"
    if avatar_webp.exists() and avatar_jpg.exists():
        print("\n=== Local Avatar ===")
        print(
            f"images/avatar-128.webp: {avatar_webp.stat().st_size:,} B | "
            f"images/avatar-128.jpg: {avatar_jpg.stat().st_size:,} B"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
