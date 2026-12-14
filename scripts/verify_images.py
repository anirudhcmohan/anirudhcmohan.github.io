#!/usr/bin/env python3
"""Verify responsive WebP variants, picture fallbacks, deduplication, and byte budgets."""

from __future__ import annotations

import hashlib
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_WEBP_WIDTH = 1184

PAGE_BUDGETS = {
    "posters.html": 235_848,
    "writings/five-days-at-sundance.html": 697_748,
    "writings/making-posters.html": 186_430,
}
TOTAL_DEDUP_BUDGET = 1_100_812
EXCLUDED_HTML = {"writings/blog-template.html"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}


class PageImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_picture = False
        self.current_sources: list[dict[str, str]] = []
        self.images: list[dict] = []
        self.preloads: list[dict[str, str]] = []
        self.meta_images: list[dict[str, str]] = []
        self.poster_links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t == "picture":
            self.in_picture = True
            self.current_sources = []
        elif t == "source" and self.in_picture:
            self.current_sources.append(attr_map)
        elif t == "img":
            self.images.append(
                {
                    "attrs": attr_map,
                    "in_picture": self.in_picture,
                    "sources": list(self.current_sources) if self.in_picture else [],
                }
            )
        elif t == "link" and attr_map.get("rel") == "preload":
            self.preloads.append(attr_map)
        elif t == "meta":
            prop = attr_map.get("property") or attr_map.get("name") or ""
            if prop in {"og:image", "twitter:image"}:
                self.meta_images.append({"key": prop, "content": attr_map.get("content", "")})
        elif t == "a" and "poster-link" in attr_map.get("class", "").split():
            self.poster_links.append(attr_map)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "picture":
            self.in_picture = False
            self.current_sources = []


def parse_srcset(srcset: str) -> list[tuple[str, int | None]]:
    entries: list[tuple[str, int | None]] = []
    for raw in srcset.split(","):
        part = raw.strip()
        if not part:
            continue
        tokens = part.split()
        url = tokens[0]
        width_desc: int | None = None
        if len(tokens) > 1 and re.fullmatch(r"\d+w", tokens[1]):
            width_desc = int(tokens[1][:-1])
        entries.append((url, width_desc))
    return entries


def main() -> int:
    errors: list[str] = []

    # 1. Verify no duplicate image assets by SHA-256 across the repository.
    seen_hashes: dict[str, Path] = {}
    for path in sorted(REPO_ROOT.rglob("*")):
        if ".git" in path.parts or not path.is_file():
            continue
        if path.suffix.lower() in IMAGE_EXTENSIONS:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest in seen_hashes:
                errors.append(
                    f"Duplicate image asset by SHA-256 ({digest[:16]}): "
                    f"{seen_hashes[digest].relative_to(REPO_ROOT)} == {path.relative_to(REPO_ROOT)}"
                )
            else:
                seen_hashes[digest] = path

    # 2. Verify duplicate poster_pale_blue_dot.png is removed.
    dup_poster = REPO_ROOT / "writings/writings-images/making-posters/poster_pale_blue_dot.png"
    if dup_poster.exists():
        errors.append(f"Duplicate file still exists: {dup_poster.relative_to(REPO_ROOT)}")

    # 3. Inspect all published HTML pages.
    page_2x_bytes: dict[str, int] = {}
    unique_2x_files: dict[Path, int] = {}

    for html_path in sorted(REPO_ROOT.rglob("*.html")):
        if ".git" in html_path.parts:
            continue
        rel_html = html_path.relative_to(REPO_ROOT).as_posix()
        if rel_html in EXCLUDED_HTML:
            continue

        parser = PageImageParser()
        parser.feed(html_path.read_text(encoding="utf-8"))

        # Check og:image and twitter:image stay PNG or JPEG.
        for meta in parser.meta_images:
            content = meta["content"]
            if not content.lower().endswith((".png", ".jpg", ".jpeg")):
                errors.append(
                    f"{rel_html}: {meta['key']} must stay PNG or JPEG, got {content!r}"
                )

        # Check index.html has no pbs.twimg.com preload/img and uses local 128x128 avatar.
        if rel_html == "index.html":
            for preload in parser.preloads:
                href = preload.get("href", "")
                if "pbs.twimg.com" in href:
                    errors.append(f"index.html: preload still points to pbs.twimg.com ({href})")
                if preload.get("as") == "image":
                    if preload.get("type") != "image/webp":
                        errors.append(f"index.html: image preload should be image/webp, got {preload}")
                    resolved = (html_path.parent / href).resolve()
                    if not resolved.exists():
                        errors.append(f"index.html: preloaded image missing: {href}")

        if rel_html == "posters.html":
            if len(parser.poster_links) != 3:
                errors.append(f"posters.html: expected 3 .poster-link anchors, got {len(parser.poster_links)}")
            for link in parser.poster_links:
                if link.get("target") != "_blank":
                    errors.append(f"posters.html: poster-link missing target=_blank: {link}")
                href = link.get("href", "")
                resolved = (html_path.parent / href).resolve()
                if not resolved.exists():
                    errors.append(f"posters.html: poster-link href missing: {href}")

        page_webp_total = 0
        for idx, img_info in enumerate(parser.images, start=1):
            attrs = img_info["attrs"]
            src = attrs.get("src", "")

            if "pbs.twimg.com" in src:
                errors.append(f"{rel_html}: img #{idx} still references pbs.twimg.com: {src}")

            if not attrs.get("width") or not attrs.get("height"):
                errors.append(f"{rel_html}: img #{idx} ({src}) missing explicit width/height")
            else:
                try:
                    w_attr = int(attrs["width"])
                    if w_attr > MAX_WEBP_WIDTH:
                        errors.append(
                            f"{rel_html}: img #{idx} ({src}) width attribute {w_attr} exceeds {MAX_WEBP_WIDTH}"
                        )
                except ValueError:
                    errors.append(f"{rel_html}: img #{idx} ({src}) non-integer width={attrs['width']!r}")

            if not img_info["in_picture"]:
                errors.append(f"{rel_html}: img #{idx} ({src}) is not wrapped in <picture>")
                continue

            webp_sources = [s for s in img_info["sources"] if s.get("type") == "image/webp"]
            if not webp_sources:
                errors.append(f"{rel_html}: img #{idx} ({src}) lacks <source type='image/webp'>")
                continue

            # Resolve fallback img
            if not src.startswith(("http://", "https://")):
                fb_path = (html_path.parent / src).resolve()
                if not fb_path.exists():
                    errors.append(f"{rel_html}: fallback img missing: {src}")
                elif rel_html == "index.html":
                    with Image.open(fb_path) as im:
                        if im.size != (128, 128):
                            errors.append(f"index.html: fallback avatar should be 128x128, got {im.size}")

            largest_webp_file: Path | None = None
            largest_webp_w = -1
            for src_tag in webp_sources:
                entries = parse_srcset(src_tag.get("srcset", ""))
                if not entries:
                    errors.append(f"{rel_html}: img #{idx} WebP <source> has empty srcset")
                for url, w_desc in entries:
                    if "pbs.twimg.com" in url:
                        errors.append(f"{rel_html}: WebP <source> references pbs.twimg.com: {url}")
                        continue
                    resolved = (html_path.parent / url).resolve()
                    if not resolved.exists():
                        errors.append(f"{rel_html}: WebP variant missing: {url}")
                        continue
                    with Image.open(resolved) as im:
                        w, h = im.size
                        if im.format != "WEBP":
                            errors.append(f"{rel_html}: {url} is {im.format}, expected WEBP")
                        if w > MAX_WEBP_WIDTH:
                            errors.append(
                                f"{rel_html}: {url} width {w}px exceeds {MAX_WEBP_WIDTH}px"
                            )
                        if w_desc is not None and w != w_desc:
                            errors.append(
                                f"{rel_html}: {url} actual width {w}px != descriptor {w_desc}w"
                            )
                        if rel_html == "index.html" and (w, h) != (128, 128):
                            errors.append(f"index.html: WebP avatar should be 128x128, got {(w, h)}")
                        if w > largest_webp_w:
                            largest_webp_w = w
                            largest_webp_file = resolved

            if rel_html in PAGE_BUDGETS and largest_webp_file is not None:
                sz = largest_webp_file.stat().st_size
                page_webp_total += sz
                unique_2x_files[largest_webp_file] = sz

        if rel_html in PAGE_BUDGETS:
            page_2x_bytes[rel_html] = page_webp_total
            budget = PAGE_BUDGETS[rel_html]
            if page_webp_total > budget:
                errors.append(
                    f"{rel_html}: 2x WebP total {page_webp_total:,} B exceeds budget {budget:,} B"
                )

    # 4. Verify making-posters.html references ../images/posters/poster_pale_blue_dot
    mp_text = (REPO_ROOT / "writings/making-posters.html").read_text(encoding="utf-8")
    if "../images/posters/poster_pale_blue_dot" not in mp_text:
        errors.append("writings/making-posters.html does not load poster_pale_blue_dot from ../images/posters/")
    if "writings-images/making-posters/poster_pale_blue_dot" in mp_text:
        errors.append("writings/making-posters.html still references old duplicate poster_pale_blue_dot path")

    # 5. Verify total deduplicated WebP payload across the three pages.
    total_dedup = sum(unique_2x_files.values())
    if total_dedup > TOTAL_DEDUP_BUDGET:
        errors.append(
            f"Total deduplicated 2x WebP payload {total_dedup:,} B exceeds budget {TOTAL_DEDUP_BUDGET:,} B"
        )

    if errors:
        print("VERIFICATION FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("VERIFICATION PASSED!")
    for page, total in page_2x_bytes.items():
        print(f"  {page}: {total:,} B (budget <= {PAGE_BUDGETS[page]:,} B)")
    print(f"  Deduplicated total: {total_dedup:,} B (budget <= {TOTAL_DEDUP_BUDGET:,} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
