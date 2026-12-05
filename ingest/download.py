"""Download the IDFM files into data/ (git-ignored) and unzip the yearly archives."""
import zipfile
from pathlib import Path

import httpx

from ingest.files import DATA_DIR, RAW_DIR

API = "https://data.iledefrance-mobilites.fr/api/explore/v2.1/catalog/datasets"
YEARS = [2022, 2023, 2024, 2025]  # 2015-2021 also exist; 2020-2021 are Covid years
QUARTERS = ["1er", "2eme"]  # 2026 quarters, published as separate datasets


def fetch(url: str, target: Path) -> None:
    if target.exists():
        return
    print(f"downloading {target.name}")
    with httpx.stream("GET", url, timeout=300, follow_redirects=True) as response:
        response.raise_for_status()
        with open(target, "wb") as f:
            for block in response.iter_bytes():
                f.write(block)


def run() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    RAW_DIR.mkdir(exist_ok=True)
    records = httpx.get(f"{API}/histo-validations-reseau-ferre/records",
                        params={"limit": 20}, timeout=60).json()["results"]
    for record in records:
        if int(record["annee"]) in YEARS:
            file = record["reseau_ferre"]
            target = DATA_DIR / file["filename"]
            fetch(file["url"], target)
            with zipfile.ZipFile(target) as archive:
                archive.extractall(RAW_DIR)
    for q in QUARTERS:
        base = f"{API}/validations-reseau-ferre-%s-{q}-trimestre/exports/csv?delimiter=%%3B"
        fetch(base % "nombre-validations-par-jour", DATA_DIR / f"valid-2026-{q}.csv")
        fetch(base % "profils-horaires-par-jour-type", DATA_DIR / f"profiles-{q}.csv")
