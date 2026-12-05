"""Ingest entry point: uv run python -m ingest.run [download|schema|ridership|profiles|stations|check]

With no argument it runs everything in order. Downloads go to the git-ignored data/ folder.
"""
import sys

from common.clickhouse import get_client
from ingest import download, profiles, ridership, stations
from ingest.files import SCHEMA_FILE


def schema_statements() -> list[str]:
    """Split every sql/NNN_*.sql file, in name order, into statements (comment lines dropped).

    001 is the base schema; later files (covariates, API tables) are applied the same way.
    """
    statements = []
    for file in sorted(SCHEMA_FILE.parent.glob("*.sql")):
        lines = [ln for ln in file.read_text().splitlines() if not ln.strip().startswith("--")]
        statements += [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
    return statements


def create_schema() -> None:
    for statement in schema_statements():
        get_client().command(statement)
    print("schema ready")


def check() -> None:
    """Row counts, and the double-counting guard (a day must come from one source file)."""
    client = get_client()
    for table in ["ridership_raw", "ridership_daily", "hourly_profile", "stations"]:
        print(table, client.query(f"SELECT count() FROM {table}").first_row[0])
    overlap = client.query(
        "SELECT count() FROM (SELECT day FROM ridership_raw GROUP BY day "
        "HAVING uniqExact(source_file) > 1)").first_row[0]
    print(f"days present in more than one source file: {overlap} (must be 0)")
    print(stations.match_report())


STEPS = {
    "download": download.run,
    "schema": create_schema,
    "ridership": ridership.run,
    "profiles": profiles.run,
    "stations": stations.run,  # after ridership: unmatched ids are matched by name
    "check": check,
}

if __name__ == "__main__":
    for step in sys.argv[1:] or list(STEPS):
        print(f"== {step}")
        STEPS[step]()
