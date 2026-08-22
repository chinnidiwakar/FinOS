#!/usr/bin/env python3
"""Extract bank/wallet brand logos from the Walnut APK into web/public/banks/.

Walnut ships its institution icons as `bank_<slug>` drawables: most as Android
vector drawables (compiled binary XML), a few as PNGs. We decode the vectors to
crisp SVG via `aapt2 dump xmltree` and copy the highest-resolution PNG otherwise.
Output filenames are `<slug>.svg` / `<slug>.png` (the `bank_` prefix dropped).

This is a one-off asset-extraction helper; the generated files are committed to
web/public/banks/. Re-run only when refreshing the logo set from a newer APK.

Usage:
  python scripts/extract_walnut_logos.py \
    --apk "/path/to/walnut.apk_or_extracted.zip" \
    --res "/path/to/extracted/res" \
    --aapt2 "$ANDROID_HOME/build-tools/<ver>/aapt2" \
    --out web/public/banks
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

# density dirs ranked best→worst for picking the sharpest PNG
_DENSITY_RANK = [
    "drawable-xxxhdpi",
    "drawable-xxhdpi",
    "drawable-xhdpi",
    "drawable-hdpi",
    "drawable-mdpi",
    "drawable-ldpi",
    "drawable-nodpi",
    "drawable",
]


def _density_key(p: Path) -> int:
    name = p.parent.name
    for i, d in enumerate(_DENSITY_RANK):
        if name == d or name.startswith(d + "-"):
            return i
    return len(_DENSITY_RANK)


def _argb_to_svg(color: str) -> tuple[str, float]:
    """#aarrggbb (aapt2) -> (#rrggbb, opacity).  Transparent -> ('none', 0)."""
    m = re.fullmatch(r"#([0-9a-fA-F]{8})", color or "")
    if not m:
        # already #rrggbb or a name
        return color or "#000000", 1.0
    aa, rr, gg, bb = (m.group(1)[i : i + 2] for i in (0, 2, 4, 6))
    alpha = int(aa, 16) / 255.0
    if alpha == 0:
        return "none", 0.0
    return f"#{rr}{gg}{bb}", round(alpha, 4)


def _attr(line: str) -> tuple[str, str] | None:
    # `    A: ...:name(0x...)="value" (Raw: "value")`  or  `=40.5`
    m = re.search(r":(\w+)\(0x[0-9a-f]+\)=(?:\"([^\"]*)\"|([^\s(]+))", line)
    if not m:
        return None
    return m.group(1), m.group(2) if m.group(2) is not None else m.group(3)


def vector_to_svg(dump: str) -> str:
    """Convert an `aapt2 dump xmltree` of a (flat) VectorDrawable to SVG."""
    vw = vh = None
    paths: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    in_vector = False
    for line in dump.splitlines():
        stripped = line.strip()
        if stripped.startswith("E: vector"):
            in_vector = True
            cur = None
            continue
        if stripped.startswith("E: path"):
            cur = {}
            paths.append(cur)
            continue
        if stripped.startswith("E: "):
            # group/clip/etc. — extractor verified none exist in this set
            cur = None
            continue
        if not stripped.startswith("A: "):
            continue
        kv = _attr(line)
        if not kv:
            continue
        name, val = kv
        if in_vector and cur is None:
            if name == "viewportWidth":
                vw = val
            elif name == "viewportHeight":
                vh = val
        elif cur is not None:
            cur[name] = val

    if vw is None or vh is None:
        raise ValueError("vector missing viewport dimensions")

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw} {vh}" '
        f'width="{vw}" height="{vh}">'
    ]
    for p in paths:
        data = p.get("pathData")
        if not data:
            continue
        attrs: list[str] = [f'd="{data}"']
        fill, fo = _argb_to_svg(p.get("fillColor", "#000000"))
        attrs.append(f'fill="{fill}"')
        if fill != "none" and fo != 1.0:
            attrs.append(f'fill-opacity="{fo}"')
        ftype = p.get("fillType")
        if ftype and ftype.lower() == "evenodd":
            attrs.append('fill-rule="evenodd"')
        stroke, so = _argb_to_svg(p.get("strokeColor", "#00000000"))
        if stroke != "none":
            attrs.append(f'stroke="{stroke}"')
            if so != 1.0:
                attrs.append(f'stroke-opacity="{so}"')
            sw = p.get("strokeWidth")
            if sw:
                attrs.append(f'stroke-width="{sw}"')
            cap = p.get("strokeLineCap")
            if cap:
                attrs.append(f'stroke-linecap="{cap}"')
            join = p.get("strokeLineJoin")
            if join:
                attrs.append(f'stroke-linejoin="{join}"')
        out.append(f'  <path {" ".join(attrs)}/>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apk", required=True, help="APK (or its .zip) for aapt2")
    ap.add_argument("--res", required=True, help="extracted res/ directory")
    ap.add_argument("--aapt2", required=True)
    ap.add_argument("--out", default="web/public/banks")
    ap.add_argument("--prefix", default="bank_")
    args = ap.parse_args()

    res = Path(args.res)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # name -> in-apk path of the (binary) vector xml, if any
    vectors: dict[str, str] = {}
    # name -> best PNG path on disk
    pngs: dict[str, Path] = {}
    for f in res.rglob(f"{args.prefix}*"):
        if not f.is_file():
            continue
        name = f.stem  # bank_icici
        if f.suffix == ".xml":
            vectors.setdefault(name, f"res/{f.parent.name}/{f.name}")
        elif f.suffix == ".png":
            if name not in pngs or _density_key(f) < _density_key(pngs[name]):
                pngs[name] = f

    names = sorted(set(vectors) | set(pngs))
    made_svg = made_png = failed = 0
    for name in names:
        slug = name[len(args.prefix):]
        if name in vectors:
            try:
                dump = subprocess.run(
                    [args.aapt2, "dump", "xmltree", "--file", vectors[name], args.apk],
                    capture_output=True, text=True, check=True,
                ).stdout
                svg = vector_to_svg(dump)
                (out / f"{slug}.svg").write_text(svg)
                made_svg += 1
                continue
            except Exception as e:  # noqa: BLE001 — fall back to PNG if present
                print(f"  ! vector decode failed for {name}: {e}", file=sys.stderr)
                failed += 1
        if name in pngs:
            shutil.copy2(pngs[name], out / f"{slug}.png")
            made_png += 1

    print(f"{len(names)} logos -> {out}  ({made_svg} svg, {made_png} png, {failed} failed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
