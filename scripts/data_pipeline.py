#!/usr/bin/env python3
"""Merge Bluebikes trip files into a normalized CSV or SQLite database."""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import date, datetime
from pathlib import Path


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


def discover_inputs(input_path: Path, output_path: Path) -> list[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() != ".csv":
            raise PipelineError(f"input file must be a CSV: {input_path}")
        candidates = [input_path]
    elif input_path.is_dir():
        candidates = sorted(
            path
            for path in input_path.rglob("*")
            if path.is_file() and path.suffix.lower() == ".csv"
        )
    else:
        raise PipelineError(f"input path does not exist: {input_path}")

    # Exclude an existing output if it is inside the input directory, otherwise
    # a later run could merge its own previously generated CSV.
    output_resolved = output_path.resolve()
    candidates = [path for path in candidates if path.resolve() != output_resolved]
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
    temp_path = make_temp_path(output_path)
    totals: Counter[str] = Counter()
    issues: Counter[str] = Counter()

    try:
        # Stream one source and one row at a time; the full multi-year dataset
        # never needs to fit in memory.
        with temp_path.open("w", encoding="utf-8", newline="") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for file_number, source in enumerate(sources, start=1):
                source_name = str(source.relative_to(input_path)) if input_path.is_dir() else source.name
                file_read = 0
                file_written = 0
                try:
                    with source.open(encoding="utf-8-sig", newline="") as text:
                        reader = csv.DictReader(text)
                        mapping = header_map(reader.fieldnames, source)
                        if mapping is None:
                            if input_path.is_file():
                                raise PipelineError(
                                    f"unrecognized trip CSV header in {source}"
                                )
                            totals["skipped"] += 1
                            print(
                                f"[{file_number}/{len(sources)}] Skipped {source_name}: "
                                "not a trip CSV",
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
                    raise PipelineError(f"failed reading {source}: {exc}") from exc
                print(
                    f"[{file_number}/{len(sources)}] Finished {source_name}: "
                    f"{file_read:,} rows read, {file_written:,} written",
                    file=sys.stderr,
                )
        # Publish only a complete output. If reading fails, the previous
        # destination remains untouched.
        temp_path.replace(output_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    print(
        f"Merged {totals['read']:,} rows from {totals['files']} files; "
        f"wrote {totals['written']:,}, filtered {totals['read'] - totals['written']:,} "
        f"to {output_path}; skipped {totals['skipped']:,} non-trip CSVs"
    )
    if issues:
        print("Invalid numeric values were blanked: " + ", ".join(
            f"{column}={count:,}" for column, count in sorted(issues.items())
        ), file=sys.stderr)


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
                # Insert bounded batches to avoid holding all rides in memory
                # while still reducing per-row database overhead.
                for raw in reader:
                    row_number += 1
                    batch.append(
                        tuple(sqlite_value(column, clean_value(raw.get(column)), row_number)
                              for column in CSV_COLUMNS)
                    )
                    if len(batch) >= args.batch_size:
                        connection.executemany(insert_sql, batch)
                        inserted += len(batch)
                        batch.clear()
                if batch:
                    connection.executemany(insert_sql, batch)
                    inserted += len(batch)

            # These indexes support common timeline and station-pair queries
            # from the dashboard.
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


def add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--overwrite", action="store_true", help="replace an existing output file")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Normalize, merge, and locally index Bluebikes trip data."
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
    try:
        args.run(args)
    except PipelineError as exc:
        parser.exit(2, f"error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
