#!/usr/bin/env python3
"""Merge Bluebikes trip files into a normalized CSV or SQLite database."""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import re
import sqlite3
import sys
import tempfile
import zipfile
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Iterator, TextIO, TypedDict


ROOT = Path(__file__).resolve().parents[1]
# Every input schema is mapped into this stable output schema; unavailable
# source fields are written as empty values.
CSV_COLUMNS = (
    "ride_id",
    "rideable_type",
    "started_at",
    "ended_at",
    "start_station_name",
    "start_station_id",
    "end_station_name",
    "end_station_id",
    "start_lat",
    "start_lng",
    "end_lat",
    "end_lng",
    "member_casual",
    "duration_seconds",
    "bike_id",
    "birth_year",
    "gender",
    "postal_code",
    "source_file",
)

# Source datasets changed column names over time. Each alias maps to the
# canonical column name above.
ALIASES = {
    "ride_id": ("ride_id",),
    "rideable_type": ("rideable_type",),
    "started_at": ("started_at", "starttime", "start date"),
    "ended_at": ("ended_at", "stoptime", "end date"),
    "start_station_name": ("start_station_name", "start station name"),
    "start_station_id": ("start_station_id", "start station id", "start station number"),
    "end_station_name": ("end_station_name", "end station name"),
    "end_station_id": ("end_station_id", "end station id", "end station number"),
    "start_lat": ("start_lat", "start station latitude"),
    "start_lng": ("start_lng", "start station longitude"),
    "end_lat": ("end_lat", "end station latitude"),
    "end_lng": ("end_lng", "end station longitude"),
    "member_casual": ("member_casual", "usertype", "member type"),
    "duration_seconds": ("duration", "tripduration", "duration_seconds"),
    "bike_id": ("bike_id", "bikeid", "bike number"),
    "birth_year": ("birth_year", "birth year"),
    "gender": ("gender",),
    "postal_code": ("postal_code", "postal code", "zip code"),
}
# Reverse the aliases once so headers can be normalized with a direct lookup.
ALIAS_TO_COLUMN = {
    alias.lower(): column
    for column, aliases in ALIASES.items()
    for alias in aliases
}

# SQLite stores numeric fields as numbers so location and duration queries can
# compare and calculate with them.
SQLITE_TYPES = {
    "start_lat": "REAL",
    "start_lng": "REAL",
    "end_lat": "REAL",
    "end_lng": "REAL",
    "duration_seconds": "REAL",
    "birth_year": "INTEGER",
}


class SnapshotStation(TypedDict):
    id: str
    name: str
    lat: float
    lng: float
    district: str


class StationObservation(TypedDict):
    names: Counter[str]
    lat_sum: float
    lng_sum: float
    coordinate_count: int


class PipelineError(Exception):
    """An expected data or command-line error."""


def parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {value!r}") from exc


def parse_datetime(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    try:
        # Newer datasets use ISO timestamps, sometimes with a trailing Z.
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        # Older Hubway files use US-style dates.
        for date_format in (
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%m/%d/%y %H:%M:%S",
            "%m/%d/%y %H:%M",
        ):
            try:
                return datetime.strptime(value, date_format)
            except ValueError:
                pass
    return None


def clean_value(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def number_value(value: str, column: str, issues: Counter[str]) -> str:
    if not value:
        return ""
    try:
        number = float(value)
    except ValueError:
        # Keep the row, but leave malformed numeric values blank and report
        # their count after processing.
        issues[column] += 1
        return ""
    if not number == number or number in (float("inf"), float("-inf")):
        issues[column] += 1
        return ""
    return str(int(number)) if number.is_integer() else format(number, ".12g")


def normalize_member_type(value: str) -> str:
    member_type = value.strip().lower()
    # Historical labels and modern labels use different words for the same
    # two rider groups.
    if member_type in {"subscriber", "registered", "member"}:
        return "member"
    if member_type in {"customer", "casual"}:
        return "casual"
    return member_type


def csv_members(source: Path) -> list[str | None]:
    if source.suffix.lower() != ".zip":
        return [None]
    try:
        with zipfile.ZipFile(source) as archive:
            return [
                name
                for name in archive.namelist()
                if PurePosixPath(name).suffix.lower() == ".csv"
                and "__MACOSX" not in PurePosixPath(name).parts
                and not PurePosixPath(name).name.startswith("._")
            ]
    except (OSError, zipfile.BadZipFile) as exc:
        raise PipelineError(f"failed opening ZIP archive {source}: {exc}") from exc


@contextmanager
def open_csv_member(source: Path, member: str | None) -> Iterator[TextIO]:
    if member is None:
        with source.open(encoding="utf-8-sig", newline="") as text:
            yield text
        return

    try:
        with zipfile.ZipFile(source) as archive:
            with archive.open(member) as binary:
                with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
                    yield text
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise PipelineError(f"failed reading {source}!{member}: {exc}") from exc


def source_label(input_path: Path, source: Path, member: str | None) -> str:
    base = source.name if input_path.is_file() else source.relative_to(input_path).as_posix()
    return f"{base}!{member}" if member else base


def discover_inputs(input_path: Path, output_path: Path) -> list[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() not in {".csv", ".zip"}:
            raise PipelineError(f"input file must be a CSV or ZIP archive: {input_path}")
        candidates = [input_path]
    elif input_path.is_dir():
        candidates = sorted(
            path
            for path in input_path.rglob("*")
            if path.is_file() and path.suffix.lower() in {".csv", ".zip"}
        )
    else:
        raise PipelineError(f"input path does not exist: {input_path}")

    # Exclude an existing output if it is inside the input directory, otherwise
    # a later run could merge its own previously generated CSV.
    output_resolved = output_path.resolve()
    candidates = [path for path in candidates if path.resolve() != output_resolved]
    # A CSV unzipped next to its archive (X.csv beside X.zip) holds the same
    # rides; reading both would count every ride twice, so keep the archive.
    archives = {path.with_suffix("").resolve() for path in candidates if path.suffix.lower() == ".zip"}
    candidates = [
        path for path in candidates
        if path.suffix.lower() != ".csv" or path.with_suffix("").resolve() not in archives
    ]
    if not candidates:
        raise PipelineError(f"no CSV inputs found under {input_path}")
    return candidates


def header_map(fieldnames: list[str] | None, source: Path) -> dict[str, str] | None:
    if not fieldnames:
        raise PipelineError(f"CSV has no header: {source}")
    mapping = {
        ALIAS_TO_COLUMN[name.strip().lower()]: name
        for name in fieldnames
        if name and name.strip().lower() in ALIAS_TO_COLUMN
    }
    # A start timestamp is the minimum signal that this is a ride-data file.
    # Directories may also contain station metadata or other unrelated CSVs.
    if "started_at" not in mapping:
        return None
    return mapping


def normalize_row(
    raw: dict[str, str | None],
    mapping: dict[str, str],
    source_name: str,
    issues: Counter[str],
) -> dict[str, str]:
    # Translate only columns present in this source; the canonical schema fills
    # the rest with blanks.
    values = {
        column: clean_value(raw.get(header))
        for column, header in mapping.items()
    }
    row = {column: values.get(column, "") for column in CSV_COLUMNS}
    row["member_casual"] = normalize_member_type(row["member_casual"])

    for column in ("start_lat", "start_lng", "end_lat", "end_lng", "duration_seconds", "birth_year"):
        row[column] = number_value(row[column], column, issues)

    # Some source formats omit duration, so calculate it when both timestamps
    # can be parsed and the resulting duration is non-negative.
    if not row["duration_seconds"]:
        started = parse_datetime(row["started_at"])
        ended = parse_datetime(row["ended_at"])
        if started and ended:
            duration = (ended - started).total_seconds()
            if duration >= 0:
                row["duration_seconds"] = str(int(duration))
    row["source_file"] = source_name
    return row


def coordinates_are_valid(row: dict[str, str]) -> bool:
    try:
        start_lat = float(row["start_lat"])
        start_lng = float(row["start_lng"])
        end_lat = float(row["end_lat"])
        end_lng = float(row["end_lng"])
    except ValueError:
        return False
    return (
        -90 <= start_lat <= 90
        and -180 <= start_lng <= 180
        and -90 <= end_lat <= 90
        and -180 <= end_lng <= 180
    )


def row_matches(row: dict[str, str], args: argparse.Namespace) -> tuple[bool, str | None]:
    # Apply filters in sequence and return a reason for summary accounting.
    started = parse_datetime(row["started_at"])
    if args.drop_invalid_times and (not started or not parse_datetime(row["ended_at"])):
        return False, "invalid-time"
    if args.from_date or args.through_date:
        if not started:
            return False, "missing-time-for-date-filter"
        ride_date = started.date()
        if args.from_date and ride_date < args.from_date:
            return False, "before-date-range"
        if args.through_date and ride_date > args.through_date:
            return False, "after-date-range"
    if args.member_type and row["member_casual"] not in args.member_type:
        return False, "member-type"
    if args.min_duration is not None or args.max_duration is not None:
        if not row["duration_seconds"]:
            return False, "missing-duration"
        duration = float(row["duration_seconds"])
        if args.min_duration is not None and duration < args.min_duration:
            return False, "short-duration"
        if args.max_duration is not None and duration > args.max_duration:
            return False, "long-duration"
    if args.require_stations and not all(
        row[column] for column in ("start_station_id", "start_station_name", "end_station_id", "end_station_name")
    ):
        return False, "missing-station"
    if args.require_coordinates and not coordinates_are_valid(row):
        return False, "invalid-coordinates"
    return True, None


def make_temp_path(destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Keep the temporary file beside the destination so replace() is atomic
    # on the same filesystem.
    handle = tempfile.NamedTemporaryFile(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
        delete=False,
    )
    handle.close()
    return Path(handle.name)


def ensure_destination(destination: Path, overwrite: bool) -> None:
    if destination.exists() and not overwrite:
        raise PipelineError(f"output already exists (use --overwrite to replace): {destination}")


def merge_csv(args: argparse.Namespace) -> None:
    input_path = args.input.resolve()
    output_path = args.output.resolve()
    if input_path == output_path:
        raise PipelineError("output must not overwrite the input")
    ensure_destination(output_path, args.overwrite)
    sources = discover_inputs(input_path, output_path)
    jobs = [(source, member) for source in sources for member in csv_members(source)]
    if not jobs:
        raise PipelineError(f"no CSV files found under {input_path}")
    temp_path = make_temp_path(output_path)
    totals: Counter[str] = Counter()
    issues: Counter[str] = Counter()

    try:
        with temp_path.open("w", encoding="utf-8", newline="") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for file_number, (source, member) in enumerate(jobs, start=1):
                source_name = source_label(input_path, source, member)
                file_read = 0
                file_written = 0
                try:
                    with open_csv_member(source, member) as text:
                        reader = csv.DictReader(text)
                        mapping = header_map(reader.fieldnames, source)
                        if mapping is None:
                            if input_path.is_file():
                                raise PipelineError(f"unrecognized trip CSV header in {source_name}")
                            totals["skipped"] += 1
                            print(
                                f"[{file_number}/{len(jobs)}] Skipped {source_name}: not a trip CSV",
                                file=sys.stderr,
                            )
                            continue
                        for raw in reader:
                            totals["read"] += 1
                            file_read += 1
                            row = normalize_row(raw, mapping, source_name, issues)
                            matched, reason = row_matches(row, args)
                            if not matched:
                                totals[f"filtered:{reason}"] += 1
                                continue
                            writer.writerow(row)
                            totals["written"] += 1
                            file_written += 1
                    totals["files"] += 1
                except (OSError, UnicodeError, csv.Error) as exc:
                    raise PipelineError(f"failed reading {source_name}: {exc}") from exc
                print(
                    f"[{file_number}/{len(jobs)}] Finished {source_name}: "
                    f"{file_read:,} rows read, {file_written:,} written",
                    file=sys.stderr,
                )
        temp_path.replace(output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    filtered = totals["read"] - totals["written"]
    print(
        f"Merged {totals['read']:,} rows from {totals['files']} files; "
        f"wrote {totals['written']:,}, filtered {filtered:,} to {output_path}; "
        f"skipped {totals['skipped']:,} non-trip CSVs"
    )
    if issues:
        print(
            "Invalid numeric values were blanked: "
            + ", ".join(f"{column}={count:,}" for column, count in sorted(issues.items())),
            file=sys.stderr,
        )


def sqlite_value(column: str, value: str, row_number: int) -> str | int | float | None:
    if value == "":
        return None
    if column in {"start_lat", "start_lng", "end_lat", "end_lng", "duration_seconds"}:
        try:
            return float(value)
        except ValueError as exc:
            raise PipelineError(f"invalid {column} at CSV row {row_number}: {value!r}") from exc
    if column == "birth_year":
        try:
            return int(value)
        except ValueError as exc:
            raise PipelineError(f"invalid {column} at CSV row {row_number}: {value!r}") from exc
    return value


def csv_to_sqlite(args: argparse.Namespace) -> None:
    input_path = args.input.resolve()
    output_path = args.output.resolve()
    if input_path == output_path:
        raise PipelineError("SQLite output must not overwrite its CSV input")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.table):
        raise PipelineError("table name must contain only letters, digits, and underscores")
    ensure_destination(output_path, args.overwrite)
    if not input_path.is_file():
        raise PipelineError(f"CSV input does not exist: {input_path}")

    temp_path = make_temp_path(output_path)
    columns_sql = ", ".join(
        f'"{column}" {SQLITE_TYPES.get(column, "TEXT")}' for column in CSV_COLUMNS
    )
    placeholders = ", ".join("?" for _ in CSV_COLUMNS)
    insert_sql = f'INSERT INTO "{args.table}" VALUES ({placeholders})'

    try:
        with sqlite3.connect(temp_path) as connection:
            connection.execute("PRAGMA journal_mode=DELETE")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(f'CREATE TABLE "{args.table}" ({columns_sql})')
            with input_path.open(encoding="utf-8-sig", newline="") as csv_file:
                reader = csv.DictReader(csv_file)
                if not reader.fieldnames or not set(CSV_COLUMNS).issubset(reader.fieldnames):
                    raise PipelineError(
                        f"CSV must contain the normalized pipeline columns: {input_path}"
                    )
                batch: list[tuple[str | int | float | None, ...]] = []
                row_number = 1
                inserted = 0
                for raw in reader:
                    row_number += 1
                    batch.append(
                        tuple(
                            sqlite_value(column, clean_value(raw.get(column)), row_number)
                            for column in CSV_COLUMNS
                        )
                    )
                    if len(batch) >= args.batch_size:
                        connection.executemany(insert_sql, batch)
                        inserted += len(batch)
                        batch.clear()
                if batch:
                    connection.executemany(insert_sql, batch)
                    inserted += len(batch)

            connection.execute(
                f'CREATE INDEX "{args.table}_started_at_idx" '
                f'ON "{args.table}" (started_at)'
            )
            connection.execute(
                f'CREATE INDEX "{args.table}_stations_idx" '
                f'ON "{args.table}" (start_station_id, end_station_id)'
            )
        temp_path.replace(output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    print(f"Imported {inserted:,} rows into {output_path} (table: {args.table})")


def station_name_key(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def load_station_snapshot() -> tuple[dict[str, SnapshotStation], dict[str, str]]:
    snapshot_path = ROOT / "data" / "Hubway_Stations_as_of_July_2017.zip"
    if not snapshot_path.is_file():
        return {}, {}

    stations: dict[str, SnapshotStation] = {}
    aliases: dict[str, str] = {}
    with zipfile.ZipFile(snapshot_path) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if not csv_names:
            return {}, {}
        with archive.open(csv_names[0]) as binary:
            with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
                for row in csv.DictReader(text):
                    station_id = clean_value(row.get("Number"))
                    name = clean_value(row.get("Name"))
                    if not station_id or not name:
                        continue
                    try:
                        latitude = float(clean_value(row.get("Latitude")))
                        longitude = float(clean_value(row.get("Longitude")))
                    except ValueError:
                        continue
                    station: SnapshotStation = {
                        "id": station_id,
                        "name": name,
                        "lat": latitude,
                        "lng": longitude,
                        "district": clean_value(row.get("District")) or "Unknown",
                    }
                    stations[station_id] = station
                    aliases[station_name_key(name)] = station_id
    return stations, aliases


def valid_point(latitude: str, longitude: str) -> tuple[float, float] | None:
    try:
        lat = float(latitude)
        lng = float(longitude)
    except ValueError:
        return None
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    return None


def dashboard_station_key(
    station_id: str,
    name: str,
    station_aliases: dict[str, str],
) -> str | None:
    normalized_name = station_name_key(name)
    if normalized_name in station_aliases:
        return station_aliases[normalized_name]
    if station_id:
        return station_id
    return f"name:{normalized_name}" if normalized_name else None


def export_dashboard_data(args: argparse.Namespace) -> None:
    input_path = args.input.resolve()
    output_path = args.output.resolve()
    if input_path == output_path:
        raise PipelineError("dashboard data output must not overwrite an input file")
    ensure_destination(output_path, args.overwrite)
    sources = discover_inputs(input_path, output_path)
    jobs = [(source, member) for source in sources for member in csv_members(source)]
    if not jobs:
        raise PipelineError(f"no CSV files found under {input_path}")

    snapshot, station_aliases = load_station_snapshot()
    month_totals: dict[str, Counter[str]] = {}
    station_totals: dict[str, dict[str, list[int]]] = {}
    station_observations: dict[str, StationObservation] = {}
    flow_totals: Counter[tuple[str, str, str]] = Counter()
    playback_samples: dict[str, list[list[object]]] = {}
    playback_seen: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    rng = random.Random(4200)

    for file_number, (source, member) in enumerate(jobs, start=1):
        source_name = source_label(input_path, source, member)
        file_read = 0
        try:
            with open_csv_member(source, member) as text:
                reader = csv.DictReader(text)
                mapping = header_map(reader.fieldnames, source)
                if mapping is None:
                    if input_path.is_file():
                        raise PipelineError(f"unrecognized trip CSV header in {source_name}")
                    totals["skipped"] += 1
                    continue

                for raw in reader:
                    totals["read"] += 1
                    file_read += 1
                    row = normalize_row(raw, mapping, source_name, Counter())
                    started = parse_datetime(row["started_at"])
                    if started is None:
                        totals["invalid_time"] += 1
                        continue

                    month = started.strftime("%Y-%m")
                    monthly = month_totals.setdefault(month, Counter())
                    monthly["rides"] += 1
                    if row["member_casual"] in {"member", "casual"}:
                        monthly[row["member_casual"]] += 1

                    start_key = dashboard_station_key(
                        row["start_station_id"], row["start_station_name"], station_aliases
                    )
                    end_key = dashboard_station_key(
                        row["end_station_id"], row["end_station_name"], station_aliases
                    )
                    for endpoint, key in (("start", start_key), ("end", end_key)):
                        name = row[f"{endpoint}_station_name"]
                        if key is None:
                            continue

                        station = station_observations.setdefault(
                            key,
                            {
                                "names": Counter(),
                                "lat_sum": 0.0,
                                "lng_sum": 0.0,
                                "coordinate_count": 0,
                            },
                        )
                        if name:
                            station["names"][name] += 1
                        point = valid_point(row[f"{endpoint}_lat"], row[f"{endpoint}_lng"])
                        if point is not None:
                            station["lat_sum"] += point[0]
                            station["lng_sum"] += point[1]
                            station["coordinate_count"] += 1

                        monthly_station = station_totals.setdefault(month, {})
                        counts = monthly_station.setdefault(key, [0, 0])
                        counts[0 if endpoint == "start" else 1] += 1

                    if start_key and end_key:
                        flow_totals[(month, start_key, end_key)] += 1

                    start_point = valid_point(row["start_lat"], row["start_lng"])
                    end_point = valid_point(row["end_lat"], row["end_lng"])
                    duration = row["duration_seconds"]
                    if start_point is not None and end_point is not None and duration:
                        playback_seen[month] += 1
                        sample = playback_samples.setdefault(month, [])
                        ride = [
                            started.strftime("%Y-%m-%dT%H:%M:%S"),
                            round(start_point[0], 5),
                            round(start_point[1], 5),
                            round(end_point[0], 5),
                            round(end_point[1], 5),
                            row["member_casual"],
                            int(float(duration)),
                        ]
                        if len(sample) < args.sample_size:
                            sample.append(ride)
                        elif args.sample_size:
                            replacement = rng.randrange(playback_seen[month])
                            if replacement < args.sample_size:
                                sample[replacement] = ride
        except (OSError, UnicodeError, csv.Error) as exc:
            raise PipelineError(f"failed reading {source_name}: {exc}") from exc

        totals["files"] += 1
        print(
            f"[{file_number}/{len(jobs)}] Read {source_name}: {file_read:,} rows",
            file=sys.stderr,
        )

    if not month_totals:
        raise PipelineError(f"no ride records with valid start times found under {input_path}")

    months = sorted(month_totals)
    month_indexes = {month: index for index, month in enumerate(months)}
    exported_stations: list[dict[str, object]] = []
    for station_id, observations in station_observations.items():
        snapshot_station = snapshot.get(station_id, {})
        coordinate_count = observations["coordinate_count"]
        if coordinate_count:
            latitude = observations["lat_sum"] / coordinate_count
            longitude = observations["lng_sum"] / coordinate_count
        else:
            latitude = snapshot_station.get("lat")
            longitude = snapshot_station.get("lng")
        names = observations["names"]
        name = names.most_common(1)[0][0] if names else snapshot_station.get("name", station_id)
        district = snapshot_station.get("district", "Unknown")
        counts = [
            [month_indexes[month], *station_totals[month][station_id]]
            for month in months
            if station_id in station_totals.get(month, {})
        ]
        exported_stations.append(
            {
                "id": station_id,
                "name": name,
                "lat": round(latitude, 5) if latitude is not None else None,
                "lng": round(longitude, 5) if longitude is not None else None,
                "district": district,
                "counts": counts,
            }
        )
    exported_stations.sort(key=lambda station: str(station["name"]).casefold())

    flow_by_month: dict[str, list[tuple[str, str, int]]] = {}
    for (month, start_key, end_key), count in flow_totals.items():
        flow_by_month.setdefault(month, []).append((start_key, end_key, count))
    exported_flows: list[list[object]] = []
    for month in months:
        top_flows = sorted(flow_by_month.get(month, []), key=lambda flow: flow[2], reverse=True)
        exported_flows.extend(
            [month_indexes[month], start_key, end_key, count]
            for start_key, end_key, count in top_flows[: args.edge_limit]
        )

    exported_playback: list[list[object]] = []
    for month in months:
        for ride in sorted(playback_samples.get(month, []), key=lambda sample: str(sample[0])):
            exported_playback.append([month_indexes[month], *ride])

    dashboard_data = {
        "meta": {
            "readRows": totals["read"],
            "invalidStartTimes": totals["invalid_time"],
            "sourceFiles": totals["files"],
            "sampleSizePerMonth": args.sample_size,
            "edgeLimitPerMonth": args.edge_limit,
        },
        "months": [
            {
                "key": month,
                "rides": month_totals[month]["rides"],
                "member": month_totals[month]["member"],
                "casual": month_totals[month]["casual"],
                "sampled": len(playback_samples.get(month, [])),
                "sampleEligible": playback_seen[month],
            }
            for month in months
        ],
        "stations": exported_stations,
        "flows": exported_flows,
        "playback": exported_playback,
    }

    temp_path = make_temp_path(output_path)
    try:
        with temp_path.open("w", encoding="utf-8", newline="") as output_file:
            output_file.write("window.BB_RIDE_DATA = ")
            json.dump(dashboard_data, output_file, separators=(",", ":"))
            output_file.write(";\n")
        temp_path.replace(output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    exported_rides = sum(month["rides"] for month in dashboard_data["months"])
    print(f"Exported {exported_rides:,} timed rides across {len(months)} months to {output_path}")


# Rough Boston-area bounds, matching dashboard/js/api.js. Ride files
# occasionally contain placeholder or GPS-error coordinates.
BOSTON_AREA = (42.15, 42.55, -71.35, -70.9)
PLAYBACK_RIDER_CODES = {"member": 0, "casual": 1}
PLAYBACK_SCHEMA = """
    CREATE TABLE rides (
        day TEXT NOT NULL,             -- YYYY-MM-DD the ride started
        start_sec INTEGER NOT NULL,    -- seconds after midnight it started
        duration INTEGER NOT NULL,     -- seconds
        start_lat REAL NOT NULL,
        start_lng REAL NOT NULL,
        end_lat REAL NOT NULL,
        end_lng REAL NOT NULL,
        rider INTEGER NOT NULL,        -- 0 member, 1 casual, 2 unknown
        electric INTEGER               -- 1 e-bike, 0 classic, NULL not recorded
    );
    CREATE TABLE days (day TEXT PRIMARY KEY, rides INTEGER NOT NULL) WITHOUT ROWID;
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
"""


def in_boston_area(point: tuple[float, float] | None) -> bool:
    if point is None:
        return False
    min_lat, max_lat, min_lng, max_lng = BOSTON_AREA
    return min_lat <= point[0] <= max_lat and min_lng <= point[1] <= max_lng


def load_previous_station_points() -> dict[str, tuple[float, float]]:
    path = ROOT / "data" / "previous_Hubway_Stations_as_of_July_2017.zip"
    if not path.is_file():
        return {}
    points: dict[str, tuple[float, float]] = {}
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith(".csv") and "__MACOSX" not in n]
        if not names:
            return {}
        with archive.open(names[0]) as binary:
            with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
                for row in csv.DictReader(text):
                    point = valid_point(clean_value(row.get("Latitude")), clean_value(row.get("Longitude")))
                    station_id = clean_value(row.get("Station ID"))
                    if station_id and point:
                        points[station_id] = point
    return points


def export_playback_database(args: argparse.Namespace) -> None:
    """Write every ride with a place on the map to SQLite, indexed by day.

    The static dashboard file can only hold a sample of rides; this database
    lets scripts/serve_dashboard.py hand the Playback view every ride of a day.
    Rides from files without coordinates (2011-2014) are placed at their
    station's location in the July 2017 station snapshot when it lists them.
    """
    input_path = args.input.resolve()
    output_path = args.output.resolve()
    if input_path == output_path:
        raise PipelineError("playback database must not overwrite an input file")
    ensure_destination(output_path, args.overwrite)
    sources = discover_inputs(input_path, output_path)
    jobs = [(source, member) for source in sources for member in csv_members(source)]
    if not jobs:
        raise PipelineError(f"no CSV files found under {input_path}")

    snapshot, station_aliases = load_station_snapshot()
    # Stations that had closed by July 2017 are only in the companion list.
    for station_id, point in load_previous_station_points().items():
        snapshot.setdefault(station_id, {"id": station_id, "name": station_id,
                                         "lat": point[0], "lng": point[1], "district": "Unknown"})

    def ride_point(row: dict[str, str], endpoint: str) -> tuple[float, float] | None:
        point = valid_point(row[f"{endpoint}_lat"], row[f"{endpoint}_lng"])
        if in_boston_area(point):
            return point
        key = dashboard_station_key(
            row[f"{endpoint}_station_id"], row[f"{endpoint}_station_name"], station_aliases
        )
        station = snapshot.get(key) if key else None
        point = (station["lat"], station["lng"]) if station else None
        return point if in_boston_area(point) else None

    totals: Counter[str] = Counter()
    day_counts: Counter[str] = Counter()
    insert_sql = "INSERT INTO rides VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
    temp_path = make_temp_path(output_path)
    try:
        with sqlite3.connect(temp_path) as connection:
            connection.execute("PRAGMA journal_mode=OFF")
            connection.execute("PRAGMA synchronous=OFF")
            connection.executescript(PLAYBACK_SCHEMA)
            batch: list[tuple[object, ...]] = []
            for file_number, (source, member) in enumerate(jobs, start=1):
                source_name = source_label(input_path, source, member)
                file_read = 0
                file_kept = 0
                try:
                    with open_csv_member(source, member) as text:
                        reader = csv.DictReader(text)
                        mapping = header_map(reader.fieldnames, source)
                        if mapping is None:
                            totals["skipped_files"] += 1
                            continue
                        # The 2011-2014 Hubway files ("Duration" column, not
                        # "tripduration") record duration in milliseconds.
                        duration_in_ms = mapping.get("duration_seconds", "").strip().lower() == "duration"
                        for raw in reader:
                            file_read += 1
                            row = normalize_row(raw, mapping, source_name, Counter())
                            started = parse_datetime(row["started_at"])
                            if started is None:
                                totals["no_time"] += 1
                                continue
                            try:
                                duration = int(float(row["duration_seconds"]))
                            except ValueError:
                                duration = -1
                            if duration_in_ms and duration > 0:
                                duration //= 1000
                            if not 0 < duration <= 86400:
                                totals["bad_duration"] += 1
                                continue
                            start_point = ride_point(row, "start")
                            end_point = ride_point(row, "end")
                            if start_point is None or end_point is None:
                                totals["no_place"] += 1
                                continue
                            day = started.strftime("%Y-%m-%d")
                            rideable = row["rideable_type"].lower()
                            batch.append((
                                day,
                                started.hour * 3600 + started.minute * 60 + started.second,
                                duration,
                                round(start_point[0], 5),
                                round(start_point[1], 5),
                                round(end_point[0], 5),
                                round(end_point[1], 5),
                                PLAYBACK_RIDER_CODES.get(row["member_casual"], 2),
                                (1 if "electric" in rideable else 0) if rideable else None,
                            ))
                            day_counts[day] += 1
                            file_kept += 1
                            if len(batch) >= args.batch_size:
                                connection.executemany(insert_sql, batch)
                                batch.clear()
                except (OSError, UnicodeError, csv.Error) as exc:
                    raise PipelineError(f"failed reading {source_name}: {exc}") from exc
                totals["read"] += file_read
                totals["kept"] += file_kept
                print(
                    f"[{file_number}/{len(jobs)}] {source_name}: "
                    f"{file_read:,} rows read, {file_kept:,} kept",
                    file=sys.stderr,
                )
            if batch:
                connection.executemany(insert_sql, batch)
            print("Indexing rides by day...", file=sys.stderr)
            connection.execute("CREATE INDEX rides_day_idx ON rides (day, start_sec)")
            connection.executemany("INSERT INTO days VALUES (?, ?)", sorted(day_counts.items()))
            connection.executemany(
                "INSERT INTO meta VALUES (?, ?)",
                [
                    ("rows_read", str(totals["read"])),
                    ("rides_kept", str(totals["kept"])),
                    ("first_day", min(day_counts) if day_counts else ""),
                    ("last_day", max(day_counts) if day_counts else ""),
                    ("built_at", datetime.now().isoformat(timespec="seconds")),
                ],
            )
        temp_path.replace(output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    dropped = totals["read"] - totals["kept"]
    print(
        f"Wrote {totals['kept']:,} of {totals['read']:,} rides to {output_path}; "
        f"dropped {dropped:,} (no start time {totals['no_time']:,}, "
        f"bad duration {totals['bad_duration']:,}, no map location {totals['no_place']:,})"
    )


def add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--overwrite", action="store_true", help="replace an existing output file")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Normalize Bluebikes trip data and prepare dashboard outputs."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    merge = commands.add_parser("merge", help="merge CSV inputs into normalized CSV")
    merge.add_argument("--input", type=Path, default=ROOT / "data", help="input file or directory")
    merge.add_argument("--output", type=Path, default=ROOT / "build" / "rides.csv")
    merge.add_argument("--from-date", type=parse_iso_date, help="include rides on/after YYYY-MM-DD")
    merge.add_argument("--through-date", type=parse_iso_date, help="include rides on/before YYYY-MM-DD")
    merge.add_argument(
        "--member-type",
        action="append",
        choices=("member", "casual"),
        help="filter by rider type; may be supplied more than once",
    )
    merge.add_argument("--min-duration", type=float, help="minimum ride duration in seconds")
    merge.add_argument("--max-duration", type=float, help="maximum ride duration in seconds")
    merge.add_argument("--require-stations", action="store_true", help="drop rows missing station IDs or names")
    merge.add_argument("--require-coordinates", action="store_true", help="drop rows with missing/out-of-range coordinates")
    merge.add_argument("--drop-invalid-times", action="store_true", help="drop rows with invalid start or end times")
    add_common_options(merge)
    merge.set_defaults(run=merge_csv)

    to_sqlite = commands.add_parser("to-sqlite", help="import a normalized CSV into SQLite")
    to_sqlite.add_argument("--input", type=Path, required=True, help="normalized CSV produced by merge")
    to_sqlite.add_argument("--output", type=Path, default=ROOT / "build" / "rides.sqlite")
    to_sqlite.add_argument("--table", default="rides", help="SQLite table name (default: rides)")
    to_sqlite.add_argument("--batch-size", type=int, default=10_000, help="insert batch size")
    add_common_options(to_sqlite)
    to_sqlite.set_defaults(run=csv_to_sqlite)

    dashboard = commands.add_parser(
        "dashboard-data", help="aggregate trip archives for the static dashboard"
    )
    dashboard.add_argument("--input", type=Path, default=ROOT / "data", help="CSV or ZIP file/directory")
    dashboard.add_argument("--output", type=Path, default=ROOT / "dashboard" / "data" / "rides.js")
    dashboard.add_argument("--sample-size", type=int, default=200, help="playback sample per month")
    dashboard.add_argument("--edge-limit", type=int, default=500, help="directed connections per month")
    add_common_options(dashboard)
    dashboard.set_defaults(run=export_dashboard_data)

    playback = commands.add_parser(
        "playback-db", help="write every ride to SQLite for the Playback view"
    )
    playback.add_argument("--input", type=Path, default=ROOT / "data", help="CSV or ZIP file/directory")
    playback.add_argument("--output", type=Path, default=ROOT / "build" / "playback.sqlite")
    playback.add_argument("--batch-size", type=int, default=20_000, help="insert batch size")
    add_common_options(playback)
    playback.set_defaults(run=export_playback_database)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "merge":
        # Reject contradictory ranges before opening or creating any files.
        if args.from_date and args.through_date and args.from_date > args.through_date:
            parser.error("--from-date must be on or before --through-date")
        if args.min_duration is not None and args.min_duration < 0:
            parser.error("--min-duration cannot be negative")
        if args.max_duration is not None and args.max_duration < 0:
            parser.error("--max-duration cannot be negative")
        if (
            args.min_duration is not None
            and args.max_duration is not None
            and args.min_duration > args.max_duration
        ):
            parser.error("--min-duration cannot exceed --max-duration")
    elif args.command == "to-sqlite" and args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    elif args.command == "playback-db" and args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    elif args.command == "dashboard-data":
        if args.sample_size < 0:
            parser.error("--sample-size cannot be negative")
        if args.edge_limit < 1:
            parser.error("--edge-limit must be at least 1")
    try:
        args.run(args)
    except PipelineError as exc:
        parser.exit(2, f"error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
