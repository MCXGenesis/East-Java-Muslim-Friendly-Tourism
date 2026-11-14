#!/usr/bin/env python3
"""
Convert an Overpass Turbo GeoJSON export (restaurants, etc.) to CSV.

Usage:
    python geojson_to_csv.py export.geojson                 # -> export.csv (selected columns)
    python geojson_to_csv.py export.geojson out.csv         # custom output name
    python geojson_to_csv.py export.geojson --all-tags      # every OSM tag becomes a column
    python geojson_to_csv.py export.geojson --named-only    # drop rows without a name

Only the Python standard library is required.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

# Columns kept in the default (compact) output, in this order.
SELECTED_TAGS = [
    "amenity",
    "cuisine",
    "brand",
    "opening_hours",
    "phone",
    "website",
    "addr:street",
    "addr:housenumber",
    "addr:city",
    "addr:postcode",
    "diet:halal",
    "halal",
    "diet:non-halal",
    "musalla",
]


def get_lat_lon(geometry):
    """Return (lat, lon) from a GeoJSON geometry. GeoJSON order is [lon, lat]."""
    if not geometry:
        return None, None
    coords = geometry.get("coordinates")
    gtype = geometry.get("type")
    try:
        if gtype == "Point":
            return coords[1], coords[0]
        # Fallback for non-point geometries: use the first coordinate found.
        while isinstance(coords[0], list):
            coords = coords[0]
        return coords[1], coords[0]
    except (TypeError, IndexError):
        return None, None


def halal_status(tags):
    """
    Normalise the OSM halal-related tags into one column.
    'yes'  -> tagged halal (diet:halal=yes/only, halal=yes)
    'no'   -> tagged not halal (diet:halal=no, diet:non-halal=yes)
    ''     -> no information (NOT the same as non-halal!)
    """
    dh = tags.get("diet:halal", "").lower()
    h = tags.get("halal", "").lower()
    nh = tags.get("diet:non-halal", "").lower()
    if dh in ("yes", "only") or h == "yes":
        return "yes"
    if dh == "no" or nh == "yes":
        return "no"
    return ""


def display_name(tags):
    for key in ("name", "name:id", "name:en", "brand", "operator"):
        if tags.get(key):
            return tags[key]
    return ""


def load_features(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    features = data.get("features", [])
    if not features:
        sys.exit("No features found in the GeoJSON file.")
    return features


def build_rows(features, all_tags, named_only):
    rows = []
    tag_keys = set()

    for feat in features:
        props = feat.get("properties", {}) or {}
        # Overpass Turbo stores the OSM id as "node/123", "way/123", "relation/123".
        full_id = feat.get("id") or props.get("@id") or ""
        osm_type, _, osm_id = str(full_id).partition("/")

        # Tags = properties without the Overpass Turbo meta keys (those start with "@").
        tags = {k: v for k, v in props.items() if not k.startswith("@")}
        lat, lon = get_lat_lon(feat.get("geometry"))

        if named_only and not display_name(tags):
            continue

        row = {
            "osm_type": osm_type,
            "osm_id": osm_id,
            "name": tags.get("name", ""),
            "display_name": display_name(tags),
            "lat": lat,
            "lon": lon,
            "halal_osm": halal_status(tags),
        }
        row["_tags"] = tags
        tag_keys.update(tags.keys())
        rows.append(row)

    base_cols = ["osm_type", "osm_id", "name", "display_name", "lat", "lon", "halal_osm"]
    if all_tags:
        extra = sorted(k for k in tag_keys if k != "name")
    else:
        extra = SELECTED_TAGS

    columns = base_cols + extra
    out = []
    for r in rows:
        tags = r.pop("_tags")
        for k in extra:
            r[k] = tags.get(k, "")
        out.append(r)
    return columns, out


def main():
    ap = argparse.ArgumentParser(description="Convert Overpass GeoJSON to CSV")
    ap.add_argument("input", help="path to the .geojson file")
    ap.add_argument("output", nargs="?", help="output .csv path (default: same name as input)")
    ap.add_argument("--all-tags", action="store_true", help="include every OSM tag as a column")
    ap.add_argument("--named-only", action="store_true", help="skip features that have no name")
    args = ap.parse_args()

    in_path = Path(args.input)
    out_path = Path(args.output) if args.output else in_path.with_suffix(".csv")

    features = load_features(in_path)
    columns, rows = build_rows(features, args.all_tags, args.named_only)

    # utf-8-sig so Excel opens accented/Unicode characters correctly.
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    named = sum(1 for r in rows if r["name"])
    halal = sum(1 for r in rows if r["halal_osm"] == "yes")
    print(f"Read {len(features)} features, wrote {len(rows)} rows -> {out_path}")
    print(f"  with name:        {named} ({named / max(len(rows), 1):.0%})")
    print(f"  tagged halal=yes: {halal}")


if __name__ == "__main__":
    main()