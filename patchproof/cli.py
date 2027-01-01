"""Command line: patchproof scan <file-or-folder> --out <dir>."""

import argparse
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

from . import __version__
from .core import DEFAULT_THRESHOLD, detect
from .exports import godot_tres_text, nine_patch_image, unity_meta_text

SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}


def _is_supported_image(path: Path) -> bool:
    """True when `path` decodes as a PNG, JPEG or WebP image."""
    try:
        with Image.open(path) as img:
            return img.format in IMAGE_FORMATS
    except Exception:
        return False


def _process(path: Path, out_dir: Path, threshold: float) -> dict:
    entry = {"file": path.name}
    try:
        img = Image.open(path)
        img.load()
    except Exception as exc:  # unreadable / corrupt file: verdict, not a crash
        entry.update(verdict="UNCERTAIN", score=None,
                     reason=f"unreadable image ({type(exc).__name__})")
        return entry
    det = detect(img, threshold=threshold)
    entry.update(
        width=det.width, height=det.height,
        # UNCERTAIN panels get no border numbers in the report: the
        # candidate borders from a failed detection are not real values
        # and must not be mistaken for them (README: "never given
        # made-up numbers"). Exports are likewise only written for
        # PROVEN panels (below).
        borders=det.borders if det.verdict == "PROVEN" else None,
        padding=det.padding,
        verdict=det.verdict,
        score=None if det.score < 0 else round(det.score, 3),
        sizes_checked=[list(s) for s in det.sizes_checked],
        corners_identical=det.corners_identical,
    )
    if det.reason:
        entry["reason"] = det.reason
    if det.verdict == "PROVEN":
        stem = path.stem
        # Exports are always PNG-based: write the panel as a PNG (even when
        # the input was JPEG/WebP), then the sidecar/meta/tres and .9.png.
        panel_name = stem + ".png"
        if path.suffix.lower() == ".png":
            shutil.copyfile(path, out_dir / panel_name)
        else:
            img.convert("RGBA").save(out_dir / panel_name)
        (out_dir / (panel_name + ".meta")).write_text(
            unity_meta_text(panel_name, det), encoding="utf-8")
        (out_dir / (stem + ".tres")).write_text(
            godot_tres_text(panel_name, det), encoding="utf-8")
        nine_patch_image(img, det).save(out_dir / (stem + ".9.png"))
        entry["exports"] = [panel_name + ".meta", stem + ".tres", stem + ".9.png"]
    elif det.verdict == "TILE":
        stem = path.stem
        entry["tile_centre"] = det.tile_centre
        entry["tile_periods"] = det.tile_periods
        c = det.tile_centre
        px, py = det.tile_periods["x"], det.tile_periods["y"]
        tile_name = stem + "_tile.png"
        img.convert("RGBA").crop(
            (c["x"], c["y"], c["x"] + px, c["y"] + py)).save(out_dir / tile_name)
        entry["exports"] = [tile_name]
    return entry


def cmd_scan(args) -> int:
    target = Path(args.path)
    out_dir = Path(args.out)
    if target.is_file():
        if (target.suffix.lower() not in SUPPORTED_SUFFIXES
                or (target.suffix.lower() != ".png"
                    and not _is_supported_image(target))):
            print(f"error: not a PNG file (or JPEG/WebP): {target}",
                  file=sys.stderr)
            return 2
        files = [target]
    elif target.is_dir():
        files = sorted(p for p in target.iterdir()
                       if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES)
        if not files:
            print(f"error: no PNG files (or JPEG/WebP) found in {target}",
                  file=sys.stderr)
            return 2
    else:
        print(f"error: no such file or folder: {target}", file=sys.stderr)
        return 2

    out_dir.mkdir(parents=True, exist_ok=True)
    entries = [_process(p, out_dir, args.threshold) for p in files]

    report = {"tool": "patchproof", "version": __version__,
              "threshold": args.threshold, "panels": entries}
    (out_dir / "report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")

    print(f"{'file':<28} {'verdict':<10} {'L':>4} {'R':>4} {'T':>4} {'B':>4}  score")
    proven = 0
    tiled = 0
    for e in entries:
        if e["verdict"] == "PROVEN":
            proven += 1
            b = e["borders"]
            print(f"{e['file']:<28} {'PROVEN':<10} {b['left']:>4} {b['right']:>4} "
                  f"{b['top']:>4} {b['bottom']:>4}  {e['score']:.2f}")
        elif e["verdict"] == "TILE":
            tiled += 1
            print(f"{e['file']:<28} {'TILE':<10} {'-':>4} {'-':>4} "
                  f"{'-':>4} {'-':>4}  {e.get('reason', '')}")
        else:
            print(f"{e['file']:<28} {'UNCERTAIN':<10} {'-':>4} {'-':>4} "
                  f"{'-':>4} {'-':>4}  {e.get('reason', '')}")
    counts = f"{proven} proven"
    if tiled:
        counts += f", {tiled} tiled"
    counts += f", {len(entries) - proven - tiled} uncertain"
    print(f"{counts} -- report: {out_dir / 'report.json'}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="patchproof",
        description="Detect 9-slice borders of game UI panels, prove each "
                    "detection by resynthesis, and export engine files.")
    parser.add_argument("--version", action="version",
                        version=f"patchproof {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="scan one image or a folder of images (PNG/JPEG/WebP)")
    scan.add_argument("path", help="an image file or a folder containing images (PNG/JPEG/WebP)")
    scan.add_argument("--out", required=True, help="output folder")
    scan.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                      help="distortion score at or below which a detection is "
                           f"PROVEN (default {DEFAULT_THRESHOLD})")
    scan.set_defaults(func=cmd_scan)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
