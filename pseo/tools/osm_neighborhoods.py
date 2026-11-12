#!/usr/bin/env python3
"""Neighborhoods from OpenStreetMap (Overpass) -> CSV "pais;uf;cidade_slug;bairro" for `pseo ingest-neighborhoods`.

Per state: every municipality relation (admin_level=8) is matched to IBGE through its `IBGE:GEOCODIGO` tag; place=suburb|
neighbourhood|quarter nodes/ways/relations inside it are its neighborhoods. City slugs come from pseo_geo.db, so the
CSV always matches the database. Data (c) OpenStreetMap contributors, ODbL: credit them on the published pages.
Usage: osm_neighborhoods.py DB OUT.csv [UF ...]   (default: all UFs; resumable, per-UF cache in OUT.csv.cache/)

Districts and the DF administrative regions carry longer IBGE codes (municipality code + suffix); they are mapped to
their municipality by the first 7 digits.
"""
import json, os, sqlite3, sys, time, urllib.parse, urllib.request

ENDPOINT = os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
PLACE = "suburb|neighbourhood|quarter"

def query(uf):
    return f"""[out:json][timeout:600];
area["ISO3166-2"="BR-{uf}"]->.s;
rel(area.s)["boundary"="administrative"]["admin_level"="8"]["IBGE:GEOCODIGO"]->.munis;
foreach.munis->.m(
  .m out tags;
  .m map_to_area->.a;
  nwr(area.a)["place"~"^({PLACE})$"]["name"];
  out tags center;
);"""

def fetch(uf, cache):
    path = os.path.join(cache, uf + ".json")
    if os.path.exists(path):
        return json.load(open(path))
    data = urllib.parse.urlencode({"data": query(uf)}).encode()
    for attempt in range(4):
        try:
            req = urllib.request.Request(ENDPOINT, data, {"User-Agent": "pseo-geo-builder/1.0"})
            with urllib.request.urlopen(req, timeout=700) as r:
                d = json.load(r)
            if not d.get("elements"):
                raise RuntimeError("empty answer (overloaded server or no data)")
            json.dump(d, open(path, "w"))
            return d
        except Exception as e:
            print(f"  {uf}: attempt {attempt+1} failed: {e}", file=sys.stderr)
            time.sleep(30 * (attempt + 1))
    return None

def write_csv(out, rows):
    tmp = out + ".tmp"
    with open(tmp, "w") as f:
        f.write("pais;uf;cidade_slug;bairro\n")
        for r in sorted(rows):
            f.write(";".join(x.replace(";", ",") for x in r) + "\n")
    os.replace(tmp, out)  # atomic: a reader never sees a half-written file

def main():
    db, out, ufs = sys.argv[1], sys.argv[2], sys.argv[3:]
    con = sqlite3.connect(db)
    slug_by_code = {c: (u, s) for c, u, s in con.execute(
        "SELECT c.ibge_code, st.code, c.slug FROM cities c JOIN states st ON st.id=c.state_id JOIN countries k ON k.id=st.country_id WHERE k.iso_code='BR'")}
    ufs = ufs or sorted({u for u, _ in slug_by_code.values()})
    cache = out + ".cache"; os.makedirs(cache, exist_ok=True)
    rows, unmatched, failed = set(), 0, []
    for uf in ufs:
        d = fetch(uf, cache)
        if d is None:
            failed.append(uf); print(f"{uf}: FAILED, rerun to retry (cached UFs are reused)", file=sys.stderr); continue
        cur = None; n = 0
        # foreach output: the municipality relation (type=relation with ref:IBGE) precedes its places.
        for el in d.get("elements", []):
            tags = el.get("tags", {})
            if el["type"] == "relation" and "IBGE:GEOCODIGO" in tags and tags.get("boundary") == "administrative":
                code = tags["IBGE:GEOCODIGO"].strip()
                cur = slug_by_code.get(code)
                if not cur and len(code) > 7:
                    # District / administrative region (DF "RAs"): IBGE municipality code + suffix. Its parent is the
                    # municipality, and the district itself counts as a neighborhood of it.
                    cur = slug_by_code.get(code[:7])
                    if cur and tags.get("name"):
                        rows.add(("BR", cur[0], cur[1], tags["name"].strip())); n += 1
                if not cur: unmatched += 1
            elif cur and tags.get("place", "") in PLACE.split("|") and tags.get("name"):
                rows.add(("BR", cur[0], cur[1], tags["name"].strip())); n += 1
        print(f"{uf}: {n} places", file=sys.stderr)
        write_csv(out, rows)  # partial CSV after every UF
        time.sleep(5)
    write_csv(out, rows)
    print(f"failed UFs: {failed or 'none'}", file=sys.stderr)
    print(f"{len(rows)} neighborhoods; municipality relations without IBGE match: {unmatched}", file=sys.stderr)

main()
