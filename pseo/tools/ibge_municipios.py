#!/usr/bin/env python3
"""Brazilian municipalities -> CSV "codigo_ibge;nome;uf;populacao" for `pseo ingest-ibge` (openspec: add-pseo-wasm-platform).

Names and UF come from the IBGE localities API; population is the resident population estimate of SIDRA table 6579
(variable 9324), for the newest period it publishes. Standard library only.
Usage: ibge_municipios.py OUT.csv
Fails (and writes nothing) if the municipality list looks incomplete or too few municipalities have a population, so a
partial download never replaces a good file. IBGE data is public: cite IBGE as the source on published pages.
"""
import gzip, json, os, sys, tempfile, time, urllib.request

LOCALIDADES = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"
SIDRA = "https://servicodados.ibge.gov.br/api/v3/agregados/6579"
MIN_MUNICIPIOS = 5500        # Brazil has 5,570 municipalities plus Fernando de Noronha (5,571 in the IBGE list)
MIN_WITH_POPULATION = 0.99

def get(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pseo-tools"}), timeout=120) as r:
                raw = r.read()
                if raw[:2] == b"\x1f\x8b": raw = gzip.decompress(raw)  # the localities API gzips even when not asked
                return json.loads(raw)
        except Exception as e:
            if i == tries - 1: raise SystemExit(f"error: {url}: {e}")
            time.sleep(2 ** i)

def main():
    if len(sys.argv) != 2: raise SystemExit(__doc__)
    out = sys.argv[1]
    muns = get(LOCALIDADES)
    rows = {}
    for m in muns:
        micro = m.get("microrregiao") or (m.get("regiao-imediata") or {})
        uf = (micro.get("mesorregiao", {}).get("UF") or micro.get("regiao-intermediaria", {}).get("UF") or {}).get("sigla")
        if not uf: raise SystemExit(f"error: no UF for municipality {m.get('id')} {m.get('nome')}")
        rows[str(m["id"])] = [str(m["id"]), m["nome"].replace(";", ","), uf, 0]
    if len(rows) < MIN_MUNICIPIOS: raise SystemExit(f"error: only {len(rows)} municipalities from IBGE")

    period = get(SIDRA + "/periodos")[-1]["id"]
    data = get(f"{SIDRA}/periodos/{period}/variaveis/9324?localidades=N6%5Ball%5D")
    found = 0
    for s in data[0]["resultados"][0]["series"]:
        code = s["localidade"]["id"]; v = s["serie"].get(period)
        if code in rows and v and v.isdigit(): rows[code][3] = int(v); found += 1
    if found < MIN_WITH_POPULATION * len(rows): raise SystemExit(f"error: population for only {found} of {len(rows)} municipalities (period {period})")

    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(out)), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("codigo_ibge;nome;uf;populacao\n")
        for code in sorted(rows): f.write(";".join(map(str, rows[code])) + "\n")
    os.replace(tmp, out)
    print(f"{len(rows)} municipalities, population for {found} (SIDRA 6579, {period}) -> {out}")

if __name__ == "__main__": main()
