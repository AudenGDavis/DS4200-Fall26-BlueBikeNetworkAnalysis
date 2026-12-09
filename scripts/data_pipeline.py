#!/usr/bin/env python3
"""Build a normalized Bluebikes SQLite database from source CSV files."""

from __future__ import annotations

import argparse
import csv
import math
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "build" / "bluebikes.sqlite"
MERGE_DISTANCE_METERS = 50
BATCH_SIZE = 10_000

ALIASES = {
    "start_id": ("start_station_id", "start station id", "start station number"),
    "end_id": ("end_station_id", "end station id", "end station number"),
    "start_station_name": ("start_station_name", "start station name"),
    "end_station_name": ("end_station_name", "end station name"),
    "start_lat": ("start_lat", "start station latitude"),
    "start_lng": ("start_lng", "start station longitude"),
    "end_lat": ("end_lat", "end station latitude"),
    "end_lng": ("end_lng", "end station longitude"),
    "start_time": ("started_at", "starttime", "start date"),
    "end_time": ("ended_at", "stoptime", "end date"),
    "bike_number": ("bike_number", "bike number", "bikeid", "bike_id"),
    "member_type": ("member_casual", "usertype", "member type"),
    "bike_type": ("rideable_type", "bike_type"),
    "zip_code": ("zip code", "postal code", "postal_code", "zip_code"),
    "gender": ("gender",),
    "birth_year": ("birth year", "birth_year"),
    "station_id": ("id", "station id", "number", "station number"),
    "station_name": ("name", "station"),
    "latitude": ("latitude", "lat"),
    "longitude": ("longitude", "long", "lng", "lon"),
}
ALIAS_TO_COLUMN = {
    alias.casefold(): column
    for column, aliases in ALIASES.items()
    for alias in aliases
}
MONTHS = {
    month.casefold(): index
    for index, month in enumerate(
        ("January", "February", "March", "April", "May", "June", "July",
         "August", "September", "October", "November", "December"),
        start=1,
    )
}
YEAR_MONTH = re.compile(r"(20\d{2})[-_]?((?:0[1-9])|(?:1[0-2]))")
YEAR = re.compile(r"20\d{2}")


class PipelineError(Exception):
    """An expected input or database error."""


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    result = value.strip()
    if not result or result.casefold() in {"null", "none", "n/a", "nan", r"\n"}:
        return None
    return result


def get_mapping(fieldnames: list[str] | None) -> dict[str, str]:
    if not fieldnames:
        return {}
    mapping: dict[str, str] = {}
    for field in fieldnames:
        if field:
            column = ALIAS_TO_COLUMN.get(field.strip().casefold())
            if column and column not in mapping:
                mapping[column] = field
    return mapping


def classify_csv(mapping: dict[str, str]) -> str | None:
    if {"start_time", "end_time"} <= mapping.keys():
        return "rides"
    if {"station_id", "station_name"} <= mapping.keys():
        return "stations"
    return None


def file_date(path: Path) -> tuple[int, int]:
    text = str(path)
    monthly_dates = YEAR_MONTH.findall(text)
    if monthly_dates:
        year, month = monthly_dates[-1]
        return int(year), int(month)

    years = YEAR.findall(text)
    if not years:
        return 0, 0
    year = int(years[-1])
    month = 0
    for month_name, month_number in MONTHS.items():
        if re.search(rf"\b{month_name}\b", text, re.IGNORECASE):
            month = month_number
            break
    if not month:
        month = 12
    return year, month


def discover_inputs(input_paths: Path | list[Path], output_path: Path) -> list[Path]:
    if isinstance(input_paths, Path):
        input_paths = [input_paths]
    if not input_paths:
        raise PipelineError("at least one CSV file or directory must be supplied")

    candidates: list[Path] = []
    for input_path in input_paths:
        if input_path.is_file():
            if input_path.suffix.casefold() != ".csv":
                raise PipelineError(f"input file must be a CSV: {input_path}")
            candidates.append(input_path)
        elif input_path.is_dir():
            directory_candidates = [
                path
                for path in input_path.rglob("*")
                if path.is_file() and path.suffix.casefold() == ".csv"
            ]
            if not directory_candidates:
                raise PipelineError(f"no CSV inputs found under {input_path}")
            candidates.extend(directory_candidates)
        else:
            raise PipelineError(f"input path does not exist: {input_path}")

    output_resolved = output_path.resolve()
    unique_candidates = {
        path.resolve(): path
        for path in candidates
        if path.resolve() != output_resolved
    }
    candidates = list(unique_candidates.values())
    candidates.sort(key=lambda path: (file_date(path), str(path)), reverse=True)
    if not candidates:
        raise PipelineError("no CSV inputs found in the supplied paths")
    return candidates


def parse_coordinate(value: str | None, label: str) -> float | None:
    text = clean(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError as exc:
        raise PipelineError(f"invalid {label} value: {text!r}") from exc
    if not math.isfinite(number):
        raise PipelineError(f"invalid {label} value: {text!r}")
    return number


def valid_coordinates(lat: float | None, longitude: float | None) -> bool:
    return (
        lat is not None
        and longitude is not None
        and -90 <= lat <= 90
        and -180 <= longitude <= 180
    )


def distance_meters(
    lat1: float,
    longitude1: float,
    lat2: float,
    longitude2: float,
) -> float:
    earth_radius = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_longitude = math.radians(longitude2 - longitude1)
    haversine = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_longitude / 2) ** 2
    )
    haversine = min(1.0, max(0.0, haversine))
    return earth_radius * 2 * math.atan2(math.sqrt(haversine), math.sqrt(1 - haversine))


def set_station(
    connection: sqlite3.Connection,
    stations: dict[str, tuple[str | None, float | None, float | None]],
    station_id: str,
    name: str | None,
    longitude: float | None,
    latitude: float | None,
) -> None:
    previous = stations.get(station_id)
    if previous is None:
        connection.execute(
            'INSERT INTO stations (id, name, "long", lat) VALUES (?, ?, ?, ?)',
            (station_id, name, longitude, latitude),
        )
        stations[station_id] = (name, longitude, latitude)
        return

    old_name, old_longitude, old_latitude = previous
    updated = (
        old_name or name,
        old_longitude if old_longitude is not None else longitude,
        old_latitude if old_latitude is not None else latitude,
    )
    if updated != previous:
        connection.execute(
            'UPDATE stations SET name = ?, "long" = ?, lat = ? WHERE id = ?',
            (*updated, station_id),
        )
        stations[station_id] = updated


def resolve_station(
    connection: sqlite3.Connection,
    stations: dict[str, tuple[str | None, float | None, float | None]],
    station_aliases: dict[str, str],
    station_id: str | None,
    name: str | None,
    longitude: float | None,
    latitude: float | None,
) -> str | None:
    if station_id is None:
        return None

    canonical_id = station_aliases.get(station_id)
    if canonical_id is not None:
        set_station(connection, stations, canonical_id, name, longitude, latitude)
        return canonical_id

    if station_id in stations:
        station_aliases[station_id] = station_id
        set_station(connection, stations, station_id, name, longitude, latitude)
        return station_id

    if valid_coordinates(latitude, longitude):
        for existing_id, (_, existing_longitude, existing_latitude) in stations.items():
            if not valid_coordinates(existing_latitude, existing_longitude):
                continue
            if distance_meters(
                latitude,
                longitude,
                existing_latitude,
                existing_longitude,
            ) <= MERGE_DISTANCE_METERS:
                station_aliases[station_id] = existing_id
                set_station(
                    connection,
                    stations,
                    existing_id,
                    name,
                    longitude,
                    latitude,
                )
                return existing_id

    station_aliases[station_id] = station_id
    set_station(connection, stations, station_id, name, longitude, latitude)
    return station_id


def normalize_member(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.casefold()
    if normalized in {"subscriber", "registered", "member"}:
        return "member"
    if normalized in {"customer", "casual"}:
        return "casual"
    return value


def normalize_gender(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.casefold()
    if normalized in {"1", "male"}:
        return "male"
    if normalized in {"2", "female"}:
        return "female"
    return None


def normalize_bike_type(value: str | None) -> str:
    return "electric" if value and "electric" in value.casefold() else "classic"


def normalize_birth_year(value: str | None, source: Path, row_number: int) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except ValueError:
        try:
            numeric_value = float(value)
        except ValueError as exc:
            raise PipelineError(
                f"invalid birth year in {source}, row {row_number}: {value!r}"
            ) from exc
        if not numeric_value.is_integer():
            raise PipelineError(
                f"invalid birth year in {source}, row {row_number}: {value!r}"
            )
        return int(numeric_value)


def station_values(
    raw: dict[str, str | None],
    mapping: dict[str, str],
    station_id_column: str,
    name_column: str,
    longitude_column: str | None,
    latitude_column: str | None,
) -> tuple[str | None, str | None, float | None, float | None]:
    station_id = clean(raw.get(mapping.get(station_id_column, "")))
    name = clean(raw.get(mapping.get(name_column, "")))
    longitude = parse_coordinate(
        raw.get(mapping.get(longitude_column, "")) if longitude_column else None,
        "longitude",
    )
    latitude = parse_coordinate(
        raw.get(mapping.get(latitude_column, "")) if latitude_column else None,
        "latitude",
    )
    if not valid_coordinates(latitude, longitude):
        return station_id, name, None, None
    return station_id, name, longitude, latitude


def import_csv(
    connection: sqlite3.Connection,
    source: Path,
    stations: dict[str, tuple[str | None, float | None, float | None]],
    station_aliases: dict[str, str],
    totals: Counter[str],
) -> None:
    with source.open(encoding="utf-8-sig", newline="") as input_file:
        reader = csv.DictReader(input_file)
        mapping = get_mapping(reader.fieldnames)
        kind = classify_csv(mapping)
        if kind is None:
            raise PipelineError(f"unrecognized ride or station CSV header: {source}")

        if kind == "stations":
            for raw in reader:
                station_id, name, longitude, latitude = station_values(
                    raw,
                    mapping,
                    "station_id",
                    "station_name",
                    "longitude",
                    "latitude",
                )
                if station_id is None:
                    continue
                resolve_station(
                    connection,
                    stations,
                    station_aliases,
                    station_id,
                    name,
                    longitude,
                    latitude,
                )
            return

        required = ("start_id", "end_id", "start_time", "end_time")
        missing_columns = [column for column in required if column not in mapping]
        if missing_columns:
            raise PipelineError(
                f"ride CSV is missing required columns {', '.join(missing_columns)}: {source}"
            )

        insert_sql = (
            "INSERT INTO rides "
            "(start_id, end_id, start_time, end_time, bike_number, member_type, "
            "bike_type, zip_code, gender, birth_year) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        batch: list[tuple[object, ...]] = []
        for row_number, raw in enumerate(reader, start=2):
            start_station_id, start_name, start_longitude, start_latitude = station_values(
                raw, mapping, "start_id", "start_station_name", "start_lng", "start_lat"
            )
            end_station_id, end_name, end_longitude, end_latitude = station_values(
                raw, mapping, "end_id", "end_station_name", "end_lng", "end_lat"
            )
            start_id = resolve_station(
                connection,
                stations,
                station_aliases,
                start_station_id,
                start_name,
                start_longitude,
                start_latitude,
            )
            end_id = resolve_station(
                connection,
                stations,
                station_aliases,
                end_station_id,
                end_name,
                end_longitude,
                end_latitude,
            )

            def value(column: str) -> str | None:
                return clean(raw.get(mapping.get(column, "")))

            birth_year = normalize_birth_year(
                value("birth_year"), source, row_number
            )
            batch.append(
                (
                    start_id,
                    end_id,
                    value("start_time"),
                    value("end_time"),
                    value("bike_number"),
                    normalize_member(value("member_type")),
                    normalize_bike_type(value("bike_type")),
                    value("zip_code"),
                    normalize_gender(value("gender")),
                    birth_year,
                )
            )
            totals["rides_read"] += 1
            if len(batch) >= BATCH_SIZE:
                connection.executemany(insert_sql, batch)
                totals["rides_written"] += len(batch)
                batch.clear()

        if batch:
            connection.executemany(insert_sql, batch)
            totals["rides_written"] += len(batch)


def make_temp_path(destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
        delete=False,
    )
    handle.close()
    return Path(handle.name)


def build_database(input_path: Path | list[Path], output_path: Path) -> Counter[str]:
    input_paths = [input_path] if isinstance(input_path, Path) else input_path
    output_path = output_path.resolve()
    if output_path in {path.resolve() for path in input_paths}:
        raise PipelineError("database output must not overwrite the CSV input")
    if output_path.suffix.casefold() == ".csv":
        raise PipelineError("database output must not use a .csv extension")
    if output_path.exists() and output_path.is_dir():
        raise PipelineError(f"database output path is a directory: {output_path}")
    sources = discover_inputs(input_paths, output_path)
    temp_path = make_temp_path(output_path)
    totals: Counter[str] = Counter()
    stations: dict[str, tuple[str | None, float | None, float | None]] = {}
    station_aliases: dict[str, str] = {}

    try:
        with sqlite3.connect(temp_path) as connection:
            connection.execute("PRAGMA journal_mode=DELETE")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                'CREATE TABLE stations (id TEXT PRIMARY KEY, name TEXT, '
                '"long" REAL, lat REAL)'
            )
            connection.execute(
                "CREATE TABLE rides ("
                "start_id TEXT, end_id TEXT, start_time TEXT, end_time TEXT, "
                "bike_number TEXT, member_type TEXT, bike_type TEXT, zip_code TEXT, "
                "gender TEXT, birth_year INTEGER)"
            )
            connection.execute(
                "CREATE TABLE connections ("
                "station_one TEXT NOT NULL, station_two TEXT NOT NULL, "
                "number_to_one INTEGER NOT NULL, number_to_from INTEGER NOT NULL, "
                "PRIMARY KEY (station_one, station_two)) WITHOUT ROWID"
            )

            for file_number, source in enumerate(sources, start=1):
                rides_before = totals["rides_written"]
                try:
                    import_csv(
                        connection,
                        source,
                        stations,
                        station_aliases,
                        totals,
                    )
                except PipelineError as exc:
                    raise PipelineError(f"failed processing {source}: {exc}") from exc
                except (OSError, UnicodeError, csv.Error, sqlite3.Error) as exc:
                    raise PipelineError(f"failed processing {source}: {exc}") from exc
                if len(sources) > 1:
                    print(
                        f"[{file_number}/{len(sources)}] Processed {source}: "
                        f"{totals['rides_written'] - rides_before:,} rides written",
                        file=sys.stderr,
                    )

            connection.execute(
                "INSERT INTO connections "
                "(station_one, station_two, number_to_one, number_to_from) "
                "SELECT "
                "CASE WHEN start_id < end_id THEN start_id ELSE end_id END, "
                "CASE WHEN start_id < end_id THEN end_id ELSE start_id END, "
                "SUM(CASE WHEN start_id < end_id THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN start_id > end_id THEN 1 ELSE 0 END) "
                "FROM rides "
                "WHERE start_id IS NOT NULL AND start_id != '' "
                "AND end_id IS NOT NULL AND end_id != '' "
                "AND start_id != end_id "
                "GROUP BY 1, 2"
            )
            connection.execute("CREATE INDEX rides_start_time_idx ON rides (start_time)")
            connection.execute("CREATE INDEX rides_start_id_idx ON rides (start_id)")
            connection.execute("CREATE INDEX rides_end_id_idx ON rides (end_id)")
            totals["stations_written"] = len(stations)
        try:
            temp_path.replace(output_path)
        except OSError as exc:
            raise PipelineError(f"failed writing SQLite database {output_path}: {exc}") from exc
    finally:
        if temp_path.exists():
            temp_path.unlink()
    return totals


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build SQLite rides and stations tables from Bluebikes CSV files."
    )
    parser.add_argument(
        "--to-sql",
        action="store_true",
        required=True,
        help="build the SQLite database from CSV input",
    )
    parser.add_argument(
        "inputs",
        nargs="*",
        type=Path,
        default=[ROOT / "data"],
        metavar="CSV_OR_DIR",
        help="one or more CSV files or directories (default: data/)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_DATABASE,
        help=f"SQLite database path (default: {DEFAULT_DATABASE})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        totals = build_database(args.inputs, args.output)
    except (PipelineError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(
        f"Created {args.output} with {totals['rides_written']:,} rides "
        f"and {totals['stations_written']:,} stations."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
