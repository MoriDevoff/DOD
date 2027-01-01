"""Build the bundled offline map from the Krasnoyarsk Krai OSM extract.

Run with Python 3.12, osmium 4.4.0, shapely 2.2.0. No build dependencies at runtime.
"""
import argparse
import collections
import gzip
import json
import math
from pathlib import Path
import sqlite3

import osmium
import shapely
from shapely.geometry import box


# Cover the city, with extra space around both game areas for panning.
WEST, SOUTH, EAST, NORTH = 92.56, 55.865, 93.25, 56.165
WORLD = 256 << 19
ROADS = {
    "motorway": "trunk", "trunk": "trunk", "primary": "primary",
    "secondary": "secondary", "tertiary": "secondary",
    "residential": "street", "unclassified": "street", "living_street": "street",
    "service": "drive", "pedestrian": "path", "path": "path", "steps": "path",
    "track": "path", "cycleway": "path", "footway": "path",
}
PLACES = {"city", "town", "suburb", "village", "neighbourhood", "quarter", "hamlet"}
AREAS = {"park", "wood", "residential", "industrial", "water", "building", "campus", "pitch"}


def project(lon, lat):
    return (round((lon + 180) * WORLD / 360),
            round((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) * WORLD / 2))


def area_type(tags):
    if tags.get("building", "no") != "no":
        return "building"
    natural, land, leisure = tags.get("natural"), tags.get("landuse"), tags.get("leisure")
    if natural == "water" or land in ("reservoir", "basin") or tags.get("waterway") == "riverbank":
        return "water"
    if tags.get("amenity") in ("university", "college", "school", "hospital", "kindergarten"):
        return "campus"
    if leisure in ("pitch", "stadium", "sports_centre"):
        return "pitch"
    if natural in ("wood", "scrub") or land == "forest":
        return "wood"
    if land in ("meadow", "grass", "recreation_ground", "cemetery", "allotments") or leisure in ("park", "garden"):
        return "park"
    if land in ("industrial", "commercial", "retail", "railway"):
        return "industrial"
    if land == "residential":
        return "residential"


def line_type(tags):
    road = tags.get("highway", "").removesuffix("_link")
    if road in ROADS:
        return ROADS[road]
    if tags.get("railway") == "rail":
        return "rail"
    if tags.get("waterway") in ("river", "stream", "canal"):
        return "stream"


def features(path):
    reader = osmium.FileProcessor(str(path)).with_locations().with_areas()
    reader = reader.with_filter(osmium.filter.KeyFilter(
        "building", "landuse", "natural", "amenity", "highway", "leisure", "railway",
        "waterway", "place", "tourism", "public_transport"))
    factory = osmium.geom.WKBFactory()
    for obj in reader:
        tags = obj.tags
        name = tags.get("name:ru") or tags.get("name") or ""
        if obj.is_node():
            if not name or not (WEST < obj.lon < EAST and SOUTH < obj.lat < NORTH):
                continue
            place = tags.get("place")
            if place in PLACES:
                kind = "district" if place in ("city", "town", "suburb") else "locality"
            elif tags.get("highway") == "bus_stop":
                kind = "stop"
            elif (tags.get("amenity") in ("university", "cinema", "theatre", "hospital", "library")
                  or tags.get("tourism") in ("attraction", "museum", "viewpoint")
                  or tags.get("railway") == "station"):
                kind = "poi"
            else:
                continue
            yield kind, shapely.Point(project(obj.lon, obj.lat)), name, ""
            continue
        if obj.is_way():
            if len(obj.nodes) < 2:
                continue
            start = obj.nodes[0].location
            if not start.valid() or not (WEST-.1 < start.lon < EAST+.1 and SOUTH-.1 < start.lat < NORTH+.1):
                continue
            kind = line_type(tags)
            make = factory.create_linestring
        elif obj.is_area():
            kind = area_type(tags)
            make = factory.create_multipolygon
        else:
            continue
        if not kind:
            continue
        try:
            geom = shapely.from_wkb(make(obj))
        except (RuntimeError, ValueError, osmium.InvalidLocationError):
            continue
        left, bottom, right, top = geom.bounds
        if left > EAST or right < WEST or bottom > NORTH or top < SOUTH:
            continue
        if not geom.is_valid:
            geom = shapely.make_valid(geom)
        for part in shapely.get_parts(geom):
            if part.geom_type == "Polygon":
                shape = shapely.Polygon([project(*p) for p in part.exterior.coords],
                                        [[project(*p) for p in hole.coords] for hole in part.interiors])
                if not shape.is_valid:
                    shape = shape.buffer(0)
            elif part.geom_type == "LineString":
                shape = shapely.LineString([project(*p) for p in part.coords])
            else:
                continue
            yield kind, shape, name, tags.get("addr:housenumber") or ""

def parts(geom):
    if geom.is_empty:
        return
    if hasattr(geom, "geoms"):
        for member in geom.geoms:
            yield from parts(member)
    else:
        yield geom


def encode(shape, x, y):
    if shape.geom_type == "Polygon":
        rings = [shape.exterior, *shape.interiors]
    else:
        rings = [shape]
    coords = []
    for ring in rings:
        if coords:
            coords.append(None)
        for px, py in ring.coords:
            coords.extend((round(px - x), round(py - y)))
    return coords


def build(features, output):
    # At display zoom 11–13 one block spans 512–2048 px. At 14–19
    # a detailed block covers about 2.7 km, regardless of the viewport.
    blocks = collections.defaultdict(lambda: collections.defaultdict(list))
    left, top = project(WEST, NORTH)
    right, bottom = project(EAST, SOUTH)
    for kind, geometry, name, number in features:
        if geometry.is_empty:
            continue
        x1, y1, x2, y2 = geometry.bounds
        for level in (10, 13):
            size = WORLD >> level
            geom = geometry
            if level == 10:
                if kind in ("building", "drive", "path", "stop", "poi", "pitch"):
                    continue
                if kind in AREAS and geometry.area < 45000:
                    continue
                if kind not in ("district", "locality"):
                    geom = geometry.simplify(36)
            pad = 32 << (18 - level)
            for x in range(max(int(x1 - pad), left) // size, min(int(x2 + pad), right) // size + 1):
                for y in range(max(int(y1 - pad), top) // size, min(int(y2 + pad), bottom) // size + 1):
                    ox, oy = x * size, y * size
                    fragment = geom
                    if x2 - x1 > size or y2 - y1 > size:
                        fragment = geom.intersection(box(ox-pad, oy-pad, ox+size+pad, oy+size+pad))
                    for part in parts(fragment):
                        if (kind in AREAS) != (part.geom_type == "Polygon"):
                            continue
                        coords = encode(part, ox, oy)
                        row = [coords]
                        if name or number:
                            row.append(name)
                        if number:
                            row.append(number)
                        blocks[level, x, y][kind].append(row)

    with sqlite3.connect(output) as db:
        db.execute("CREATE TABLE tile(z INTEGER,x INTEGER,y INTEGER,data BLOB,PRIMARY KEY(z,x,y)) WITHOUT ROWID")
        for key, block in sorted(blocks.items()):
            raw = json.dumps(block, ensure_ascii=False, separators=(",", ":")).encode()
            db.execute("INSERT INTO tile VALUES(?,?,?,?)", (*key, gzip.compress(raw, 6, mtime=0)))
    print(len(blocks), "blocks written to", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new file for the generated map")
    build(features(args.source), args.output)
