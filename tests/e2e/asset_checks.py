#!/usr/bin/env python3
"""SVG, PNG, banner redesign, documentation link, and neutrality validators."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from PIL import Image

E2E_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = E2E_DIR / "fixtures"
ROOT_DIR = E2E_DIR.parent.parent
ASSETS_DIR = ROOT_DIR / "docs" / "assets"
SCREENSHOTS_DIR = ASSETS_DIR / "screenshots"

EXPECTED_SVGS: dict[str, tuple[int, int]] = {
    "hero-ru.svg": (1280, 340),
    "hero-en.svg": (1280, 340),
    "architecture-ru.svg": (1280, 380),
    "architecture-en.svg": (1280, 380),
    "traffic-flow-ru.svg": (1280, 314),
    "traffic-flow-en.svg": (1280, 314),
    "modes-ru.svg": (1280, 352),
    "modes-en.svg": (1280, 352),
    "rotation-cycle-ru.svg": (1280, 284),
    "rotation-cycle-en.svg": (1280, 284),
    "platforms-ru.svg": (1280, 282),
    "platforms-en.svg": (1280, 282),
    "social-preview.svg": (1280, 640),
}

EXPECTED_SCREENSHOTS: tuple[str, ...] = (
    "desk.png",
    "nodes.png",
    "hops.png",
    "logs.png",
    "settings.png",
)

EXACT_SIZE_SVGS: set[str] = {"hero-ru.svg", "hero-en.svg", "social-preview.svg"}

FORBIDDEN_LEGACY_HEX: set[str] = {"#E0A458", "#0E0F11", "#15171A", "#262A2F"}
ALLOWED_STATUS_HEX: set[str] = {"#6DBE8C", "#4ADE80", "#E06C5F", "#F87171"}
REQUIRED_GRAPHITE_CANVAS: set[str] = {"#0A0A0C"}
REQUIRED_GRAPHITE_SURFACE: set[str] = {"#131317", "#0E0E11", "#1B1B21"}
REQUIRED_GRAPHITE_FG: set[str] = {"#F4F4F6", "#FFFFFF", "#C8C8D2"}

_ALLOWED_SVG_URLS: set[str] = {
    "http://www.w3.org/2000/svg",
    "https://www.w3.org/2000/svg",
    "http://www.w3.org/1999/xlink",
    "https://www.w3.org/1999/xlink",
}

_PUBLIC_FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("throne", re.compile(r"(?<![A-Za-z])throne(?:_vless|_db|-\d+)?(?![A-Za-z])", re.IGNORECASE)),
    ("agvpn", re.compile(r"(?<![A-Za-z])agvpn(?![A-Za-z])", re.IGNORECASE)),
    ("clash_compound", re.compile(r"(?<![A-Za-z])clash[\s_-]*(?:api[\s_-]*port|api|verge|port)(?![A-Za-z])", re.IGNORECASE)),
    ("xray", re.compile(r"(?<![A-Za-z])xray(?:vless)?(?![A-Za-z])", re.IGNORECASE)),
    ("shlyuz", re.compile(r"(?<![A-Za-z])shlyuz(?![A-Za-z])", re.IGNORECASE)),
    ("shlyuz_cyr_brand", re.compile(r"ШЛЮЗ|«Шлюз»|(?<![А-Яа-яЁё])Шлюз(?:а|у|ом|е)?(?![А-Яа-яЁё])")),
    ("opencode_warp", re.compile(r"(?<![A-Za-z])opencode[-_ ]warp(?![A-Za-z])", re.IGNORECASE)),
]


def load_hero_baseline() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "hero_baseline.json").read_text(encoding="utf-8"))


def _image_pixels(im: Image.Image) -> list[Any]:
    fn = getattr(im, "get_flattened_data", None)
    if callable(fn):
        return list(fn())
    return list(im.getdata())


def compute_dhash_16x8(im: Image.Image) -> str:
    g = im.convert("L").resize((17, 8), Image.Resampling.LANCZOS)
    px = _image_pixels(g)
    bits = 0
    for r in range(8):
        for c in range(16):
            bits = (bits << 1) | (1 if px[r * 17 + c] > px[r * 17 + c + 1] else 0)
    return f"{bits:032x}"


def compute_grid_16x4(im: Image.Image) -> list[int]:
    g = im.convert("L").resize((16, 4), Image.Resampling.LANCZOS)
    return [int(v) for v in _image_pixels(g)]


def hamming_hex(hex_a: str, hex_b: str) -> int:
    return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()


def extract_rect_coords(svg_text: str) -> list[tuple[str, str, str, str]]:
    root = ET.fromstring(svg_text)
    coords: list[tuple[str, str, str, str]] = []
    for el in root.iter():
        if el.tag.endswith("rect"):
            coords.append(
                (
                    str(el.attrib.get("x", "0")),
                    str(el.attrib.get("y", "0")),
                    str(el.attrib.get("width", "0")),
                    str(el.attrib.get("height", "0")),
                )
            )
    return coords


def rect_coords_jaccard(
    coords_a: list[tuple[str, str, str, str]] | list[list[str]],
    coords_b: list[tuple[str, str, str, str]] | list[list[str]],
) -> float:
    set_a = {tuple(str(x) for x in item) for item in coords_a}
    set_b = {tuple(str(x) for x in item) for item in coords_b}
    union = set_a | set_b
    if not union:
        return 0.0
    return len(set_a & set_b) / len(union)


def _raster_stats(png_path: Path, expected_size: tuple[int, int]) -> dict[str, Any]:
    with Image.open(png_path) as im:
        size = (im.width, im.height)
        rgb = im.convert("RGB")
        px = _image_pixels(rgb)
        step = max(1, len(px) // 8000)
        sampled = px[::step]
        unique_colors = len(set(sampled))
        lums = [int(0.299 * r + 0.587 * g + 0.114 * b) for (r, g, b) in sampled]
        spread = (max(lums) - min(lums)) if lums else 0
    return {
        "size": size,
        "size_ok": size == expected_size,
        "unique_colors": unique_colors,
        "luminance_spread": spread,
        "non_blank": spread >= 40 and unique_colors >= 50,
    }


def validate_svg_file(svg_path: Path, expected_size: tuple[int, int]) -> dict[str, Any]:
    errors: list[str] = []
    if not svg_path.is_file():
        return {"ok": False, "path": str(svg_path), "errors": ["missing file"]}

    svg_text = svg_path.read_text(encoding="utf-8")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        return {"ok": False, "path": str(svg_path), "errors": [f"XML parse error: {exc}"]}

    exp_w, exp_h = expected_size
    w_attr = root.attrib.get("width", "").replace("px", "").strip()
    h_attr = root.attrib.get("height", "").replace("px", "").strip()
    viewbox = root.attrib.get("viewBox", "").strip()

    flexible_diagram = svg_path.name in EXPECTED_SVGS and svg_path.name not in EXACT_SIZE_SVGS
    raster_expected_size = expected_size
    try:
        actual_w = int(w_attr)
        actual_h = int(h_attr)
    except ValueError:
        actual_w = -1
        actual_h = -1

    if flexible_diagram:
        if actual_w != exp_w or actual_h < 240:
            errors.append(f"dimension mismatch: got {w_attr}x{h_attr}, expected {exp_w}x(>=240)")
            expected_vb = f"0 0 {exp_w} {exp_h}"
        else:
            raster_expected_size = (actual_w, actual_h)
            expected_vb = f"0 0 {actual_w} {actual_h}"
        if viewbox != expected_vb:
            errors.append(f"viewBox mismatch: got {viewbox!r}, expected {expected_vb!r}")
    else:
        if w_attr != str(exp_w) or h_attr != str(exp_h):
            errors.append(f"dimension mismatch: got {w_attr}x{h_attr}, expected {exp_w}x{exp_h}")
        if viewbox != f"0 0 {exp_w} {exp_h}":
            errors.append(f"viewBox mismatch: got {viewbox!r}, expected {'0 0 ' + str(exp_w) + ' ' + str(exp_h)!r}")

    urls = re.findall(r"https?://[^\s\"'<>)]+", svg_text, flags=re.IGNORECASE)
    external_urls = [u for u in urls if u.lower() not in _ALLOWED_SVG_URLS]
    if external_urls:
        errors.append(f"external URLs found: {external_urls}")

    for el in root.iter():
        local_tag = el.tag.rsplit("}", 1)[-1].lower()
        if local_tag in ("image", "use"):
            href = (el.attrib.get("href") or el.attrib.get("{http://www.w3.org/1999/xlink}href") or "").strip()
            if href.lower().startswith(("http://", "https://", "//")):
                errors.append(f"external <{local_tag}> href: {href}")

    raster_info: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="shluz-svg-") as td:
        for tool in ("rsvg-convert", "resvg"):
            out_png = Path(td) / f"{tool}.png"
            proc = subprocess.run(
                [tool, str(svg_path), "-o", str(out_png)] if tool == "rsvg-convert" else [tool, str(svg_path), str(out_png)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode != 0 or not out_png.is_file():
                errors.append(f"{tool} failed rc={proc.returncode}: {proc.stderr.strip()}")
                continue
            stats = _raster_stats(out_png, raster_expected_size)
            raster_info[tool] = stats
            if not stats["size_ok"]:
                errors.append(f"{tool} output size {stats['size']} != {raster_expected_size}")
            if not stats["non_blank"]:
                errors.append(
                    f"{tool} output appears blank/flat: spread={stats['luminance_spread']}, unique={stats['unique_colors']}"
                )

    return {
        "ok": len(errors) == 0,
        "path": str(svg_path),
        "errors": errors,
        "raster": raster_info,
    }


def check_svg_monochrome_palette(svg_text: str) -> dict[str, Any]:
    colors = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}\b", svg_text)}
    for r_s, g_s, b_s in re.findall(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,[^)]*)?\)", svg_text, flags=re.IGNORECASE):
        r, g, b = min(255, int(r_s)), min(255, int(g_s)), min(255, int(b_s))
        colors.add(f"#{r:02X}{g:02X}{b:02X}")

    legacy_hits = sorted(colors & FORBIDDEN_LEGACY_HEX)
    saturated_hits: list[str] = []
    for c in sorted(colors - ALLOWED_STATUS_HEX - FORBIDDEN_LEGACY_HEX):
        r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        if max(r, g, b) - min(r, g, b) > 24:
            saturated_hits.append(c)

    has_canvas = bool(colors & REQUIRED_GRAPHITE_CANVAS)
    has_surface = bool(colors & REQUIRED_GRAPHITE_SURFACE)
    has_fg = bool(colors & REQUIRED_GRAPHITE_FG)
    errors: list[str] = []
    if legacy_hits:
        errors.append(f"forbidden v1.0 hex/rgb tokens present: {legacy_hits}")
    if saturated_hits:
        errors.append(f"non-monochrome saturated colors present: {saturated_hits}")
    if not has_canvas:
        errors.append(f"missing graphite canvas {sorted(REQUIRED_GRAPHITE_CANVAS)}")
    if not has_surface:
        errors.append(f"missing graphite surface {sorted(REQUIRED_GRAPHITE_SURFACE)}")
    if not has_fg:
        errors.append(f"missing graphite foreground {sorted(REQUIRED_GRAPHITE_FG)}")
    return {
        "ok": len(errors) == 0,
        "colors": sorted(colors),
        "legacy_hits": legacy_hits,
        "saturated_hits": saturated_hits,
        "errors": errors,
    }


def check_hero_redesign(svg_path: Path, baseline_entry: dict[str, Any], forbidden_markers: list[str]) -> dict[str, Any]:
    errors: list[str] = []
    raw_bytes = svg_path.read_bytes()
    svg_text = raw_bytes.decode("utf-8")
    new_sha = hashlib.sha256(raw_bytes).hexdigest()

    if new_sha == baseline_entry["sha256"]:
        errors.append("hero SVG sha256 is identical to v1.0 baseline")

    palette = check_svg_monochrome_palette(svg_text)
    if not palette["ok"]:
        errors.extend(palette["errors"])

    marker_hits = [m for m in forbidden_markers if m in svg_text]
    if marker_hits:
        errors.append(f"v1.0 markers still present: {marker_hits}")

    new_rects = extract_rect_coords(svg_text)
    jaccard = rect_coords_jaccard(new_rects, baseline_entry["v1_rect_coords"])
    if jaccard >= 0.50:
        errors.append(f"rect geometry too similar to v1.0 (Jaccard={jaccard:.3f} >= 0.50)")

    with tempfile.TemporaryDirectory(prefix="shluz-hero-") as td:
        out_png = Path(td) / "hero.png"
        subprocess.run(["rsvg-convert", str(svg_path), "-o", str(out_png)], check=True, timeout=20)
        with Image.open(out_png) as im:
            new_dhash = compute_dhash_16x8(im)
            new_grid = compute_grid_16x4(im)

    hamming = hamming_hex(new_dhash, baseline_entry["dhash_16x8"])
    if hamming < 20:
        errors.append(f"dHash Hamming distance too small ({hamming}/128 < 20 — trivial color swap or unchanged layout)")

    base_grid = baseline_entry["grid_16x4"]
    grid_mae = sum(abs(a - b) for a, b in zip(new_grid, base_grid)) / len(base_grid)

    return {
        "ok": len(errors) == 0,
        "sha256": new_sha,
        "dhash_hamming": hamming,
        "rect_jaccard": jaccard,
        "grid_mae": grid_mae,
        "marker_hits": marker_hits,
        "palette": palette,
        "errors": errors,
    }


def validate_png_assets(baseline: dict[str, Any] | None = None) -> dict[str, Any]:
    if baseline is None:
        baseline = load_hero_baseline()
    errors: list[str] = []
    details: dict[str, Any] = {}

    sp = ASSETS_DIR / "social-preview.png"
    if not sp.is_file():
        errors.append("missing docs/assets/social-preview.png")
    else:
        sp_bytes = sp.read_bytes()
        sp_sha = hashlib.sha256(sp_bytes).hexdigest()
        stats = _raster_stats(sp, (1280, 640))
        details["social-preview.png"] = {"bytes": len(sp_bytes), "sha256": sp_sha, **stats}
        if len(sp_bytes) <= 10_000:
            errors.append("social-preview.png is unexpectedly small")
        if not stats["size_ok"]:
            errors.append(f"social-preview.png size {stats['size']} != (1280, 640)")
        if not stats["non_blank"]:
            errors.append("social-preview.png appears blank/flat")
        if sp_sha == baseline.get("social_preview_v1_sha256"):
            errors.append("social-preview.png is still identical to v1.0 baseline")

    v1_prefixes = baseline.get("screenshot_v1_sha256_prefixes", {})
    for name in EXPECTED_SCREENSHOTS:
        p = SCREENSHOTS_DIR / name
        if not p.is_file():
            errors.append(f"missing docs/assets/screenshots/{name}")
            continue
        raw = p.read_bytes()
        prefix = hashlib.sha256(raw).hexdigest()[:16]
        stats = _raster_stats(p, (1140, 720))
        details[f"screenshots/{name}"] = {"bytes": len(raw), "sha256_prefix": prefix, **stats}
        if not stats["size_ok"]:
            errors.append(f"screenshots/{name} size {stats['size']} != (1140, 720)")
        if not stats["non_blank"]:
            errors.append(f"screenshots/{name} appears blank/flat")
        if prefix == v1_prefixes.get(name):
            errors.append(f"screenshots/{name} still matches v1.0 baseline sha256 prefix {prefix}")

    return {"ok": len(errors) == 0, "errors": errors, "details": details}


def validate_markdown_docs(root_dir: Path = ROOT_DIR) -> dict[str, Any]:
    required_files = [
        "README.md",
        "README.en.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "NOTICE",
        "docs/ARCHITECTURE.md",
        "docs/ARCHITECTURE.en.md",
    ]
    errors: list[str] = []
    for rel in required_files:
        if not (root_dir / rel).is_file():
            errors.append(f"missing doc file: {rel}")

    link_files = ["README.md", "README.en.md", "docs/ARCHITECTURE.md", "docs/ARCHITECTURE.en.md"]
    broken_links: list[str] = []
    badge_errors: list[str] = []

    for rel in link_files:
        fp = root_dir / rel
        if not fp.is_file():
            continue
        text = fp.read_text(encoding="utf-8")
        # Markdown links/images & HTML img src
        targets = re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", text)
        targets += re.findall(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', text, flags=re.IGNORECASE)
        for tgt in targets:
            if tgt.startswith(("http://", "https://", "data:", "#")):
                if "img.shields.io" in tgt and ("E0A458" in tgt.upper() or "0E0F11" in tgt.upper()):
                    badge_errors.append(f"{rel}: v1.0 amber/slate colors in shields badge: {tgt}")
                continue
            resolved = (fp.parent / tgt).resolve()
            if not resolved.exists():
                broken_links.append(f"{rel} -> {tgt}")

    if broken_links:
        errors.append(f"broken local image links: {broken_links}")
    if badge_errors:
        errors.extend(badge_errors)

    # Check R1-R5 bilingual documentation coverage across README.md + README.en.md
    ru_text = (root_dir / "README.md").read_text(encoding="utf-8") if (root_dir / "README.md").is_file() else ""
    en_text = (root_dir / "README.en.md").read_text(encoding="utf-8") if (root_dir / "README.en.md").is_file() else ""
    combined = ru_text + "\n" + en_text

    if not re.search(r"\b(Inter|JetBrains Mono)\b", combined):
        errors.append("R2 font documentation missing (expected Inter / JetBrains Mono in README)")
    if re.search(r"\bGeist\b", combined):
        errors.append("R2 stale v1.0 font reference 'Geist' still in README")
    if not re.search(r"(/api/subscriptions|подписк.*работоспособн|subscription)", combined, re.IGNORECASE):
        errors.append("R3 subscription feature not documented in README")
    if not re.search(r"(/api/nodes/check|проверк.*узл|health[\s_-]?check)", combined, re.IGNORECASE):
        errors.append("R3 node health check not documented in README")
    if not re.search(r"(избранн|favorite)", combined, re.IGNORECASE):
        errors.append("R4 favorites feature not documented in README")
    if not re.search(r"(быстрейш|fastest)", combined, re.IGNORECASE):
        errors.append("R4 fastest-node feature not documented in README")
    if not re.search(r"(резервн|backup)", combined, re.IGNORECASE):
        errors.append("R4 backup export/import not documented in README")
    if not re.search(r"(SHLUZ_DATA_DIR|XDG_DATA_HOME|XDG_CONFIG_HOME)", combined):
        errors.append("R5 XDG / SHLUZ_DATA_DIR writable state paths not documented in README")
    if not re.search(r"(Core API|API ядра)", combined, re.IGNORECASE):
        errors.append("Neutral Core API / API ядра label not documented in README")

    return {"ok": len(errors) == 0, "errors": errors, "broken_links": broken_links}


def scan_neutrality(text: str, *, scope: str = "public") -> list[dict[str, str]]:
    """Scan text for forbidden third-party / legacy product strings.

    scope='public': UI DOM, API JSON responses, SVGs.
    scope='docs': Markdown documentation (catches capitalized 'Шлюз', permits lowercase generic 'шлюз').
    scope='backend': Python source files (exempts internal sing-box 'clash_api' key).
    """
    hits: list[dict[str, str]] = []
    for name, pat in _PUBLIC_FORBIDDEN_PATTERNS:
        for m in pat.finditer(text):
            matched = m.group(0)
            after = text[m.end() : m.end() + 1]
            if scope == "backend" and matched == "clash_api" and not after.isalnum() and after != "_":
                continue
            hits.append({"rule": name, "match": matched})

    if scope == "public":
        for m in re.finditer(r"(?<![A-Za-z])clash(?![A-Za-z])", text, re.IGNORECASE):
            hits.append({"rule": "clash_bare", "match": m.group(0)})
        for m in re.finditer(r"шлюз", text, re.IGNORECASE):
            hits.append({"rule": "shlyuz_cyr_any", "match": m.group(0)})
    elif scope == "docs":
        for m in re.finditer(r"(?<![A-Za-z])clash(?![A-Za-z])", text, re.IGNORECASE):
            hits.append({"rule": "clash_bare", "match": m.group(0)})

    return hits


def _run_self_check() -> int:
    baseline = load_hero_baseline()
    hero_ru = ASSETS_DIR / "hero-ru.svg"
    res = validate_svg_file(hero_ru, (1280, 340))
    if not res["ok"]:
        print(json.dumps({"ok": False, "step": "validate_svg_file", "res": res}, indent=2))
        return 1

    # Verify synthetic color-swap detector catches trivial color replacement against v1.0 baseline
    v1_hero_ru = FIXTURES_DIR / "hero_v1_ru.svg"
    orig_text = (v1_hero_ru if v1_hero_ru.is_file() else hero_ru).read_text(encoding="utf-8")
    swapped = (
        orig_text.replace("#E0A458", "#F4F4F6")
        .replace("#0E0F11", "#0A0A0C")
        .replace("#15171A", "#131317")
        .replace("#262A2F", "#23232A")
        .replace("#E6E8EA", "#F4F4F6")
        .replace("#8A9099", "#848492")
    )
    with tempfile.TemporaryDirectory(prefix="shluz-swap-") as td:
        swap_svg = Path(td) / "hero-swapped.svg"
        swap_svg.write_text(swapped, encoding="utf-8")
        swap_res = check_hero_redesign(swap_svg, baseline["hero-ru.svg"], baseline["v1_forbidden_markers"])
    if swap_res["ok"]:
        print(json.dumps({"ok": False, "step": "color_swap_detector", "error": "Failed to reject trivial color swap"}))
        return 1

    # Verify neutrality scanner catches bad tokens and allows OpenCode / internal clash_api
    bad_hits = scan_neutrality("Throne Clash API OpenCode-WARP", scope="public")
    good_hits = scan_neutrality("Shluz OpenCode launcher Core API", scope="public")
    backend_hits = scan_neutrality('"clash_api": {"external_controller": "127.0.0.1:9091"}', scope="backend")
    if len(bad_hits) < 3 or good_hits or backend_hits:
        print(
            json.dumps(
                {"ok": False, "step": "neutrality_scanner", "bad_hits": bad_hits, "good_hits": good_hits, "backend_hits": backend_hits}
            )
        )
        return 1

    print(
        json.dumps(
            {
                "ok": True,
                "rsvg_and_resvg": True,
                "synthetic_color_swap_rejected": True,
                "swap_dhash_hamming": swap_res["dhash_hamming"],
                "neutrality_selftest": True,
            }
        )
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Shluz asset & doc checks")
    ap.add_argument("--self-check", action="store_true")
    args = ap.parse_args()
    if args.self_check:
        return _run_self_check()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
