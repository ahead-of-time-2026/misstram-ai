"""Stations next to the big venues.

Keys are IDFM `id_zdc` codes (one code per interchange, all lines included), checked against the
Q2 2026 daily ridership dataset on 5 Dec 2026. IDFM labels are abbreviated (e.g. "COUR ST-EMILI."),
so always join on the id, never on the name.
"""

VENUE_STATIONS: dict[str, dict[str, str]] = {
    "Accor Arena": {
        "71607": "Bercy",
        "71576": "Cour Saint-Émilion",
    },
    "Stade de France": {
        "72211": "La Plaine–Stade de France",
        "72206": "Stade de France–Saint-Denis",
        "72285": "Saint-Denis–Porte de Paris",
    },
    "Parc des Princes": {
        "71084": "Porte de Saint-Cloud",
        "71124": "Exelmans",
        "71169": "Porte d'Auteuil",
    },
    "Paris La Défense Arena": {
        "71517": "La Défense",
        "71485": "Esplanade de La Défense",
    },
    "Roland-Garros / Jean-Bouin": {
        "71169": "Porte d'Auteuil",
        "73658": "Michel-Ange–Molitor",
    },
}

STATION_NAMES: dict[str, str] = {
    station_id: name for stations in VENUE_STATIONS.values() for station_id, name in stations.items()
}

VENUE_STATION_IDS: list[str] = sorted(STATION_NAMES)
