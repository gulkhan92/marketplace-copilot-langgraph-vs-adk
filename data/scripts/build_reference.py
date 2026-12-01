"""Build data/reference/br_states.geojson from the IBGE Malhas API.

Request: country level (BR), state subdivision (intrarregiao=UF), minimal quality. The API
returns IBGE numeric state codes in the codarea property. They are joined to
data/reference/br_state_codes.csv to add the UF abbreviation, name and region.
Data source: IBGE (Instituto Brasileiro de Geografia e Estatistica). Attribution required.
"""

from __future__ import annotations

import csv
import json
import sys
from typing import Any

import httpx
from _common import DATA_DIR

URL = "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR"
PARAMS = {
    "formato": "application/vnd.geo+json",
    "qualidade": "minima",
    "intrarregiao": "UF",
}
CODES = DATA_DIR / "reference" / "br_state_codes.csv"
OUT = DATA_DIR / "reference" / "br_states.geojson"
PRECISION = 3  # decimal degrees, roughly 100 m, enough for a country-level map


def round_coords(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, PRECISION)
    if isinstance(value, list):
        return [round_coords(item) for item in value]
    return value


def main() -> int:
    with CODES.open(encoding="utf-8") as handle:
        by_code = {row["ibge_code"]: row for row in csv.DictReader(handle)}
    response = httpx.get(URL, params=PARAMS, timeout=60, follow_redirects=True)
    response.raise_for_status()
    collection = response.json()
    features = []
    for feature in collection["features"]:
        code = str(feature["properties"]["codarea"])
        row = by_code[code]
        feature["properties"] = {
            "ibge_code": code,
            "UF": row["uf"],
            "name": row["state_name"],
            "region": row["region"],
        }
        feature["geometry"]["coordinates"] = round_coords(feature["geometry"]["coordinates"])
        features.append(feature)
    if len(features) != len(by_code):
        print(f"Expected {len(by_code)} states, received {len(features)}", file=sys.stderr)
        return 1
    OUT.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Wrote {OUT.relative_to(DATA_DIR.parent)} with {len(features)} states")
    return 0


if __name__ == "__main__":
    sys.exit(main())
