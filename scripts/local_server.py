#!/usr/bin/env python3
"""Serve the local dashboard and read-only SQLite data API."""

from __future__ import annotations

import argparse
import calendar
import json
import sqlite3
from datetime import date, datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"
DEFAULT_DATABASE = ROOT / "build" / "bluebikes.sqlite"
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
DEFAULT_LIMIT = 1_000
MAX_LIMIT = 10_000

RIDE_FIELDS = {
    "start_id": "r.start_id",
    "end_id": "r.end_id",
    "bike_number": "r.bike_number",
    "member_type": "r.member_type",
    "bike_type": "r.bike_type",
    "zip_code": "r.zip_code",
    "gender": "r.gender",
    "birth_year": "r.birth_year",
}
RIDE_TIME_FIELDS = {
    "start_time_from": ("r.start_time", ">="),
    "start_time_to": ("r.start_time", "<="),
    "end_time_from": ("r.end_time", ">="),
    "end_time_to": ("r.end_time", "<="),
}
COORDINATE_FIELDS = {
    "start_lat": "ss.lat",
    "start_lng": 'ss."long"',
    "end_lat": "es.lat",
    "end_lng": 'es."long"',
}


def normalize_timestamp(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(
            tzinfo=None
        ).isoformat(sep=" ")
    except ValueError:
        for date_format in (
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%m/%d/%y %H:%M:%S",
            "%m/%d/%y %H:%M",
        ):
            try:
                return datetime.strptime(value, date_format).isoformat(sep=" ")
            except ValueError:
                continue
    return None


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args: object,
        database_path: Path,
        directory: str,
        **kwargs: object,
    ) -> None:
        self.database_path = database_path
        super().__init__(*args, directory=directory, **kwargs)

    def _local_origin(self) -> str | None:
        origin = self.headers.get("Origin")
        if not origin:
            return None
        parsed = urlsplit(origin)
        if parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS:
            return origin
        return None

    def _request_is_local(self) -> bool:
        host = self.headers.get("Host", "")
        return urlsplit(f"//{host}").hostname in LOCAL_HOSTS

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = self._local_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def _open_database(self) -> sqlite3.Connection:
        database_uri = f"{self.database_path.as_uri()}?mode=ro"
        connection = sqlite3.connect(database_uri, uri=True, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.create_function("normalized_timestamp", 1, normalize_timestamp)
        return connection

    def _api_error(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def do_OPTIONS(self) -> None:
        if not self._request_is_local() or not self._local_origin():
            self._api_error(403, "Only requests from localhost are allowed.")
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self._local_origin() or "")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self) -> None:
        if not self._request_is_local():
            self._api_error(403, "Only localhost connections are allowed.")
            return

        request = urlsplit(self.path)
        if not request.path.startswith("/api/"):
            super().do_GET()
            return

        origin = self.headers.get("Origin")
        if origin and not self._local_origin():
            self._api_error(403, "Only requests from localhost are allowed.")
            return

        if request.path == "/api/health":
            self._health()
        elif request.path == "/api/stations":
            self._stations(parse_qs(request.query))
        elif request.path == "/api/station-counts":
            self._station_counts(parse_qs(request.query))
        elif request.path == "/api/playback-bins":
            self._playback_bins(parse_qs(request.query))
        elif request.path == "/api/rides":
            self._rides(parse_qs(request.query))
        elif request.path == "/api/connections":
            self._connections(parse_qs(request.query))
        elif request.path == "/api/network":
            self._network(parse_qs(request.query))
        else:
            self._api_error(404, "Unknown API endpoint.")

    def _health(self) -> None:
        try:
            with self._open_database() as connection:
                connection.execute("SELECT 1 FROM rides LIMIT 1").fetchone()
                connection.execute("SELECT 1 FROM stations LIMIT 1").fetchone()
        except sqlite3.Error as error:
            print(f"Database health check failed: {error}")
            self._api_error(
                503,
                "Could not open the rides database. Create it with "
                "'./pipeline --to-sql'.",
            )
            return
        self._send_json(200, {"status": "ok"})

    def _parse_integer(
        self,
        params: dict[str, list[str]],
        name: str,
        default: int,
        minimum: int,
        maximum: int,
    ) -> int:
        raw_value = self._single_parameter(params, name)
        if raw_value is None:
            return default
        try:
            value = int(raw_value)
        except ValueError as error:
            raise ValueError(f"{name} must be an integer.") from error
        if not minimum <= value <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}.")
        return value

    def _single_parameter(
        self,
        params: dict[str, list[str]],
        name: str,
    ) -> str | None:
        values = params.get(name)
        if values is None:
            return None
        if len(values) != 1 or not values[0].strip():
            raise ValueError(f"{name} must be supplied once with a value.")
        return values[0].strip()

    def _validate_parameters(
        self,
        params: dict[str, list[str]],
        allowed: set[str],
    ) -> None:
        unknown = set(params) - allowed
        if unknown:
            raise ValueError(f"Unknown filter parameter: {sorted(unknown)[0]}.")

    def _ride_filters(
        self,
        params: dict[str, list[str]],
    ) -> tuple[list[str], list[object]]:
        clauses: list[str] = []
        values: list[object] = []
        for field, column in RIDE_FIELDS.items():
            value = self._single_parameter(params, field)
            if value is not None:
                if value.casefold() in {"null", "none"}:
                    clauses.append(f"{column} IS NULL")
                else:
                    clauses.append(f"{column} = ?")
                    values.append(value)
        for field, (column, operator) in RIDE_TIME_FIELDS.items():
            value = self._single_parameter(params, field)
            if value is not None:
                normalized = normalize_timestamp(value)
                if normalized is None:
                    raise ValueError(f"{field} must be a valid timestamp.")
                if field.endswith("_to") and " " not in value and "T" not in value:
                    normalized = f"{normalized[:10]} 23:59:59.999999"
                clauses.append(f"normalized_timestamp({column}) {operator} ?")
                values.append(normalized)
        for field, column in COORDINATE_FIELDS.items():
            value = self._single_parameter(params, field)
            if value is not None:
                try:
                    coordinate = float(value)
                except ValueError as error:
                    raise ValueError(f"{field} must be a number.") from error
                lower, upper = (-90, 90) if field.endswith("lat") else (-180, 180)
                if not lower <= coordinate <= upper:
                    raise ValueError(f"{field} is outside its valid range.")
                clauses.append(f"{column} = ?")
                values.append(coordinate)

        for endpoint, station_alias in (("start", "ss"), ("end", "es")):
            for axis, column, low, high in (
                ("lat", f"{station_alias}.lat", -90, 90),
                ("lng", f'{station_alias}."long"', -180, 180),
            ):
                for bound_name, operator in (
                    (f"{endpoint}_min_{axis}", ">="),
                    (f"{endpoint}_max_{axis}", "<="),
                ):
                    value = self._single_parameter(params, bound_name)
                    if value is None:
                        continue
                    try:
                        coordinate = float(value)
                    except ValueError as error:
                        raise ValueError(f"{bound_name} must be a number.") from error
                    if not low <= coordinate <= high:
                        raise ValueError(f"{bound_name} is outside its valid range.")
                    clauses.append(f"{column} {operator} ?")
                    values.append(coordinate)

        for field, column in (
            ("start_name", "ss.name"),
            ("end_name", "es.name"),
        ):
            value = self._single_parameter(params, field)
            if value is not None:
                escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                clauses.append(f"{column} LIKE ? ESCAPE '\\'")
                values.append(f"%{escaped}%")
        return clauses, values

    @staticmethod
    def _where(clauses: list[str]) -> str:
        return f"WHERE {' AND '.join(clauses)}" if clauses else ""

    def _stations(self, params: dict[str, list[str]]) -> None:
        allowed = {
            "id", "name", "long", "lat", "min_lat", "max_lat",
            "min_lng", "max_lng", "limit", "offset",
            *RIDE_FIELDS.keys(), *RIDE_TIME_FIELDS.keys(), *COORDINATE_FIELDS.keys(),
            "start_min_lat", "start_max_lat", "start_min_lng", "start_max_lng",
            "end_min_lat", "end_max_lat", "end_min_lng", "end_max_lng",
            "start_name", "end_name",
        }
        try:
            self._validate_parameters(params, allowed)
            limit = self._parse_integer(params, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
            offset = self._parse_integer(params, "offset", 0, 0, 2_147_483_647)
            ride_clauses, values = self._ride_filters(params)
            station_filters: list[str] = []
            station_values: list[object] = []
            for field, column in (("id", "s.id"), ("long", 's."long"'), ("lat", "s.lat")):
                value = self._single_parameter(params, field)
                if value is not None:
                    is_null = value.casefold() in {"null", "none"}
                    if field in {"long", "lat"} and not is_null:
                        try:
                            value = float(value)
                        except ValueError as error:
                            raise ValueError(f"{field} must be a number.") from error
                        lower, upper = (-90, 90) if field == "lat" else (-180, 180)
                        if not lower <= value <= upper:
                            raise ValueError(f"{field} is outside its valid range.")
                    if is_null:
                        station_filters.append(f"{column} IS NULL")
                    else:
                        station_filters.append(f"{column} = ?")
                        station_values.append(value)
            name = self._single_parameter(params, "name")
            if name is not None:
                escaped = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                station_filters.append("s.name LIKE ? ESCAPE '\\'")
                station_values.append(f"%{escaped}%")
            for field, column, low, high in (
                ("min_lat", "s.lat", -90, 90),
                ("max_lat", "s.lat", -90, 90),
                ("min_lng", 's."long"', -180, 180),
                ("max_lng", 's."long"', -180, 180),
            ):
                value = self._single_parameter(params, field)
                if value is None:
                    continue
                try:
                    coordinate = float(value)
                except ValueError as error:
                    raise ValueError(f"{field} must be a number.") from error
                if not low <= coordinate <= high:
                    raise ValueError(f"{field} is outside its valid range.")
                operator = ">=" if field.startswith("min_") else "<="
                station_filters.append(f"{column} {operator} ?")
                station_values.append(coordinate)

            month_expression = """
            CASE
                WHEN substr(r.start_time, 5, 1) = '-'
                    THEN CAST(substr(r.start_time, 6, 2) AS INTEGER)
                WHEN instr(r.start_time, '/') > 0
                    THEN CAST(substr(r.start_time, 1, instr(r.start_time, '/') - 1) AS INTEGER)
                ELSE NULL
            END
            """
            query = f"""
            WITH station_observations AS (
                SELECT r.start_id AS station_id, {month_expression} AS ride_month,
                       1 AS start_rides, 0 AS end_rides
                FROM rides AS r
                LEFT JOIN stations AS ss ON ss.id = r.start_id
                LEFT JOIN stations AS es ON es.id = r.end_id
                {self._where(ride_clauses + ["r.start_id IS NOT NULL", "r.start_id != ''"])}
                UNION ALL
                SELECT r.end_id AS station_id, {month_expression} AS ride_month,
                       0 AS start_rides, 1 AS end_rides
                FROM rides AS r
                LEFT JOIN stations AS ss ON ss.id = r.start_id
                LEFT JOIN stations AS es ON es.id = r.end_id
                {self._where(ride_clauses + ["r.end_id IS NOT NULL", "r.end_id != ''"])}
            ),
            station_totals AS (
                SELECT station_id, SUM(start_rides) AS departures,
                       SUM(end_rides) AS arrivals,
                       SUM(start_rides + end_rides) AS total_rides,
                       SUM(CASE WHEN ride_month IN (12, 1, 2)
                           THEN start_rides + end_rides ELSE 0 END) AS winter_rides,
                       SUM(CASE WHEN ride_month BETWEEN 1 AND 12
                           THEN start_rides + end_rides ELSE 0 END) AS seasonal_rides
                FROM station_observations
                GROUP BY station_id
            )
            SELECT
                s.id AS station_id, s.name AS station_name, s.lat AS lat,
                s."long" AS lng, COALESCE(t.departures, 0) AS departures,
                COALESCE(t.arrivals, 0) AS arrivals,
                COALESCE(t.total_rides, 0) AS total_rides,
                COALESCE(t.winter_rides, 0) AS winter_rides,
                COALESCE(t.seasonal_rides, 0) AS seasonal_rides
            FROM stations AS s
            LEFT JOIN station_totals AS t ON t.station_id = s.id
            {self._where(station_filters)}
            ORDER BY s.name, s.id
            LIMIT ? OFFSET ?
            """
            rows = self._load_rows(query, (*values, *values, *station_values, limit + 1, offset))
        except ValueError as error:
            self._api_error(400, str(error))
            return
        except sqlite3.Error as error:
            print(f"Station query failed: {error}")
            self._api_error(500, "The station query failed.")
            return
        has_more = len(rows) > limit
        self._send_json(
            200,
            {"stations": rows[:limit], "limit": limit, "offset": offset, "has_more": has_more},
        )

    def _station_counts(self, params: dict[str, list[str]]) -> None:
        fast_parameters = {"limit", "offset", "start_time_from", "start_time_to"}
        if set(params) - fast_parameters:
            self._stations(params)
            return

        try:
            self._validate_parameters(params, fast_parameters)
            limit = self._parse_integer(params, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
            offset = self._parse_integer(params, "offset", 0, 0, 2_147_483_647)
            start_time = self._single_parameter(params, "start_time_from")
            end_time = self._single_parameter(params, "start_time_to")
            conditions: list[str] = []
            values: list[object] = []
            if start_time is not None or end_time is not None:
                normalized_start = normalize_timestamp(start_time) if start_time else None
                normalized_end = normalize_timestamp(end_time) if end_time else None
                if (start_time is not None and normalized_start is None) or (
                    end_time is not None and normalized_end is None
                ):
                    raise ValueError("start_time_from and start_time_to must be valid timestamps.")
                if normalized_start and normalized_start < "2015-01-01":
                    self._stations(params)
                    return
                if normalized_end and normalized_end < "2015-01-01":
                    self._stations(params)
                    return
                if normalized_start and normalized_end and normalized_start > normalized_end:
                    raise ValueError("start_time_from must be on or before start_time_to.")
                if normalized_start is not None:
                    conditions.append("r.start_time >= ?")
                    values.append(normalized_start)
                if normalized_end is not None:
                    if end_time and " " not in end_time and "T" not in end_time:
                        normalized_end = f"{normalized_end[:10]} 23:59:59.999999"
                    conditions.append("r.start_time <= ?")
                    values.append(normalized_end)

            index_name = "rides_start_time_idx" if conditions else "rides_start_id_idx"
            end_index_name = "rides_start_time_idx" if conditions else "rides_end_id_idx"
            time_filter = f"AND {' AND '.join(conditions)}" if conditions else ""
            query = f"""
                WITH station_counts AS (
                    SELECT station_id, SUM(departures) AS departures,
                           SUM(arrivals) AS arrivals
                    FROM (
                        SELECT r.start_id AS station_id, COUNT(*) AS departures,
                               0 AS arrivals
                        FROM rides AS r INDEXED BY {index_name}
                        WHERE r.start_id IS NOT NULL AND r.start_id != ''
                          {time_filter}
                        GROUP BY r.start_id
                        UNION ALL
                        SELECT r.end_id AS station_id, 0 AS departures,
                               COUNT(*) AS arrivals
                        FROM rides AS r INDEXED BY {end_index_name}
                        WHERE r.end_id IS NOT NULL AND r.end_id != ''
                          {time_filter}
                        GROUP BY r.end_id
                    )
                    GROUP BY station_id
                )
                SELECT s.id AS station_id, s.name AS station_name,
                       s.lat AS lat, s."long" AS lng,
                       COALESCE(c.departures, 0) AS departures,
                       COALESCE(c.arrivals, 0) AS arrivals,
                       COALESCE(c.departures, 0) + COALESCE(c.arrivals, 0)
                           AS total_rides
                FROM stations AS s
                LEFT JOIN station_counts AS c ON c.station_id = s.id
                ORDER BY s.name, s.id
                LIMIT ? OFFSET ?
            """
            rows = self._load_rows(
                query,
                (*values, *values, limit + 1, offset),
            )
        except ValueError as error:
            self._api_error(400, str(error))
            return
        except sqlite3.Error as error:
            print(f"Station count query failed: {error}")
            self._api_error(500, "The station count query failed.")
            return
        has_more = len(rows) > limit
        self._send_json(
            200,
            {
                "stations": rows[:limit],
                "limit": limit,
                "offset": offset,
                "has_more": has_more,
            },
        )

    def _playback_bins(self, params: dict[str, list[str]]) -> None:
        try:
            self._validate_parameters(params, {"level", "month", "date"})
            level = self._single_parameter(params, "level")
            if level == "month":
                if "month" in params or "date" in params:
                    raise ValueError("Month bins do not accept month or date filters.")
                rows = self._load_rows(
                    """
                    SELECT month_key AS key, COUNT(*) AS count
                    FROM (
                        SELECT CASE
                            WHEN substr(r.start_time, 5, 1) = '-'
                                THEN substr(r.start_time, 1, 7)
                            ELSE substr(
                                normalized_timestamp(r.start_time), 1, 7
                            )
                        END AS month_key
                        FROM rides AS r
                    )
                    WHERE month_key IS NOT NULL AND month_key != ''
                    GROUP BY month_key
                    ORDER BY month_key
                    """,
                    (),
                )
                bins = [
                    {"key": row["key"], "label": row["key"], "count": row["count"]}
                    for row in rows
                ]
                self._send_json(200, {"level": level, "bins": bins})
                return

            if level == "day":
                if "date" in params:
                    raise ValueError("Day bins require a month, not a date.")
                month = self._single_parameter(params, "month")
                if month is None:
                    raise ValueError("Day bins require a month in YYYY-MM format.")
                try:
                    month_start = date.fromisoformat(f"{month}-01")
                except ValueError as error:
                    raise ValueError("month must be a valid YYYY-MM value.") from error
                if month != month_start.strftime("%Y-%m"):
                    raise ValueError("month must be a valid YYYY-MM value.")
                start_date = month_start
                if month_start.month == 12:
                    end_date = date(month_start.year + 1, 1, 1)
                else:
                    end_date = date(month_start.year, month_start.month + 1, 1)
                group_position = 9
                bin_count = calendar.monthrange(month_start.year, month_start.month)[1]
                selected_value = month
                filter_name = "month"
            elif level == "hour":
                if "month" in params:
                    raise ValueError("Hour bins require a date, not a month.")
                selected_value = self._single_parameter(params, "date")
                if selected_value is None:
                    raise ValueError("Hour bins require a date in YYYY-MM-DD format.")
                try:
                    start_date = date.fromisoformat(selected_value)
                except ValueError as error:
                    raise ValueError("date must be a valid YYYY-MM-DD value.") from error
                if selected_value != start_date.isoformat():
                    raise ValueError("date must be a valid YYYY-MM-DD value.")
                end_date = date.fromordinal(start_date.toordinal() + 1)
                group_position = 12
                bin_count = 24
                filter_name = "date"
            else:
                raise ValueError("level must be month, day, or hour.")

            start_timestamp = datetime.combine(start_date, datetime.min.time()).isoformat(
                sep=" "
            )
            end_timestamp = datetime.combine(end_date, datetime.min.time()).isoformat(
                sep=" "
            )
            if start_date >= date(2015, 1, 1):
                time_filter = "r.start_time >= ? AND r.start_time < ?"
            else:
                time_filter = (
                    "normalized_timestamp(r.start_time) >= ? AND "
                    "normalized_timestamp(r.start_time) < ?"
                )
            rows = self._load_rows(
                f"""
                SELECT substr(normalized_timestamp(r.start_time), {group_position}, 2)
                           AS key,
                       COUNT(*) AS count
                FROM rides AS r
                WHERE {time_filter}
                GROUP BY key
                ORDER BY key
                """,
                (start_timestamp, end_timestamp),
            )
            counts = {int(row["key"]): row["count"] for row in rows if row["key"]}
            if level == "day":
                bins = [
                    {
                        "key": f"{selected_value}-{day:02d}",
                        "label": str(day),
                        "count": counts.get(day, 0),
                    }
                    for day in range(1, bin_count + 1)
                ]
            else:
                bins = [
                    {
                        "key": f"{hour:02d}",
                        "label": datetime.strptime(f"{hour:02d}", "%H").strftime(
                            "%I %p"
                        ).lstrip("0"),
                        "count": counts.get(hour, 0),
                    }
                    for hour in range(bin_count)
                ]
            self._send_json(
                200,
                {"level": level, filter_name: selected_value, "bins": bins},
            )
        except ValueError as error:
            self._api_error(400, str(error))
        except sqlite3.Error as error:
            print(f"Playback histogram query failed: {error}")
            self._api_error(500, "The playback histogram query failed.")

    def _rides(self, params: dict[str, list[str]]) -> None:
        allowed = {
            *RIDE_FIELDS.keys(), *RIDE_TIME_FIELDS.keys(), *COORDINATE_FIELDS.keys(),
            "start_min_lat", "start_max_lat", "start_min_lng", "start_max_lng",
            "end_min_lat", "end_max_lat", "end_min_lng", "end_max_lng",
            "start_name", "end_name", "limit", "offset",
        }
        try:
            self._validate_parameters(params, allowed)
            limit = self._parse_integer(params, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
            offset = self._parse_integer(params, "offset", 0, 0, 2_147_483_647)
            time_fields = {"start_time_from", "start_time_to"}
            has_only_start_time_filters = (
                bool(set(params) & time_fields)
                and set(params) - {"limit", "offset"} <= time_fields
            )
            use_indexed_time_filter = has_only_start_time_filters
            indexed_clauses: list[str] = []
            indexed_values: list[object] = []
            if has_only_start_time_filters:
                for field, operator in (
                    ("start_time_from", ">="),
                    ("start_time_to", "<="),
                ):
                    value = self._single_parameter(params, field)
                    if value is None:
                        continue
                    normalized = normalize_timestamp(value)
                    if normalized is None:
                        raise ValueError(f"{field} must be a valid timestamp.")
                    if normalized < "2015-01-01":
                        use_indexed_time_filter = False
                    if field == "start_time_to" and " " not in value and "T" not in value:
                        normalized = f"{normalized[:10]} 23:59:59.999999"
                    indexed_clauses.append(f"r.start_time {operator} ?")
                    indexed_values.append(normalized)
                if (
                    params.get("start_time_from")
                    and params.get("start_time_to")
                    and indexed_values[0] > indexed_values[-1]
                ):
                    raise ValueError("start_time_from must be on or before start_time_to.")
            if use_indexed_time_filter:
                clauses, values = indexed_clauses, indexed_values
            else:
                clauses, values = self._ride_filters(params)
            query = f"""
                SELECT r.start_id, r.end_id, r.start_time, r.end_time,
                       r.bike_number, r.member_type, r.bike_type, r.zip_code,
                       r.gender, r.birth_year,
                       ss.name AS start_name, ss.lat AS start_lat,
                       ss."long" AS start_lng, es.name AS end_name,
                       es.lat AS end_lat, es."long" AS end_lng
                FROM rides AS r
                LEFT JOIN stations AS ss ON ss.id = r.start_id
                LEFT JOIN stations AS es ON es.id = r.end_id
                {self._where(clauses)}
                ORDER BY r.start_time, r.start_id, r.end_id
                LIMIT ? OFFSET ?
            """
            rows = self._load_rows(query, (*values, limit + 1, offset))
        except ValueError as error:
            self._api_error(400, str(error))
            return
        except sqlite3.Error as error:
            print(f"Ride query failed: {error}")
            self._api_error(500, "The ride query failed.")
            return
        has_more = len(rows) > limit
        self._send_json(
            200,
            {"rides": rows[:limit], "limit": limit, "offset": offset, "has_more": has_more},
        )

    def _connections(self, query_params: dict[str, list[str]]) -> None:
        allowed = {"station_one", "station_two", "limit", "offset"}
        try:
            self._validate_parameters(query_params, allowed)
            limit = self._parse_integer(query_params, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
            offset = self._parse_integer(query_params, "offset", 0, 0, 2_147_483_647)
            clauses: list[str] = []
            values: list[object] = []
            for field in ("station_one", "station_two"):
                station_id = self._single_parameter(query_params, field)
                if station_id is not None:
                    clauses.append(f"{field} = ?")
                    values.append(station_id)
        except ValueError as error:
            self._api_error(400, str(error))
            return

        try:
            has_connections = self._load_rows(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'connections'",
                (),
            )
            if not has_connections:
                self._api_error(
                    503,
                    "The connections table is missing. Rebuild the database with "
                    "'./pipeline --to-sql'.",
                )
                return
            query = f"""
                SELECT station_one, station_two, number_to_one, number_to_from
                FROM connections
                {self._where(clauses)}
                ORDER BY station_one, station_two
                LIMIT ? OFFSET ?
            """
            rows = self._load_rows(query, (*values, limit + 1, offset))
        except sqlite3.Error as error:
            print(f"Connection query failed: {error}")
            self._api_error(500, "The connection query failed.")
            return

        has_more = len(rows) > limit
        self._send_json(
            200,
            {
                "connections": rows[:limit],
                "limit": limit,
                "offset": offset,
                "has_more": has_more,
            },
        )

    def _network(self, query_params: dict[str, list[str]]) -> None:
        allowed = {
            *RIDE_FIELDS.keys(), *RIDE_TIME_FIELDS.keys(), *COORDINATE_FIELDS.keys(),
            "start_min_lat", "start_max_lat", "start_min_lng", "start_max_lng",
            "end_min_lat", "end_max_lat", "end_min_lng", "end_max_lng",
            "start_name", "end_name", "limit", "offset", "threshold",
            "bbox_south", "bbox_north", "bbox_west", "bbox_east",
        }
        try:
            self._validate_parameters(query_params, allowed)
            limit = self._parse_integer(query_params, "limit", MAX_LIMIT, 1, MAX_LIMIT)
            offset = self._parse_integer(query_params, "offset", 0, 0, 2_147_483_647)
            threshold = self._parse_integer(query_params, "threshold", 1, 1, 2_147_483_647)
            bbox_fields = ("bbox_south", "bbox_north", "bbox_west", "bbox_east")
            bbox_values: list[float] = []
            if any(field in query_params for field in bbox_fields):
                if not all(field in query_params for field in bbox_fields):
                    raise ValueError("All four bbox parameters must be supplied together.")
                for field in bbox_fields:
                    value = self._single_parameter(query_params, field)
                    try:
                        coordinate = float(value) if value is not None else float("nan")
                    except ValueError as error:
                        raise ValueError(f"{field} must be a number.") from error
                    bbox_values.append(coordinate)
                south, north, west, east = bbox_values
                if not -90 <= south <= 90 or not -90 <= north <= 90:
                    raise ValueError("bbox latitude values must be between -90 and 90.")
                if not -180 <= west <= 180 or not -180 <= east <= 180:
                    raise ValueError("bbox longitude values must be between -180 and 180.")
                if south > north or west > east:
                    raise ValueError("bbox minimum values must not exceed maximum values.")

            time_fields = {"start_time_from", "start_time_to"}
            non_ride_fields = {"limit", "offset", "threshold", *bbox_fields}
            has_only_start_time_filters = (
                bool(set(query_params) & time_fields)
                and set(query_params) <= time_fields | non_ride_fields
            )
            ride_clauses: list[str] = []
            values: list[object] = []
            use_indexed_time_filter = has_only_start_time_filters
            if has_only_start_time_filters:
                for field, operator in (
                    ("start_time_from", ">="),
                    ("start_time_to", "<="),
                ):
                    value = self._single_parameter(query_params, field)
                    if value is None:
                        continue
                    normalized = normalize_timestamp(value)
                    if normalized is None:
                        raise ValueError(f"{field} must be a valid timestamp.")
                    # Preserve normalized comparisons for legacy non-ISO timestamps.
                    if normalized < "2015-01-01":
                        use_indexed_time_filter = False
                    if field == "start_time_to" and " " not in value and "T" not in value:
                        normalized = f"{normalized[:10]} 23:59:59.999999"
                    ride_clauses.append(f"r.start_time {operator} ?")
                    values.append(normalized)
                if (
                    query_params.get("start_time_from")
                    and query_params.get("start_time_to")
                    and values[0] > values[-1]
                ):
                    raise ValueError("start_time_from must be on or before start_time_to.")
            if not use_indexed_time_filter:
                ride_clauses, values = self._ride_filters(query_params)
        except ValueError as error:
            self._api_error(400, str(error))
            return

        try:
            has_connections = bool(
                self._load_rows(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'connections'",
                    (),
                )
            )
            if has_connections and not ride_clauses:
                bbox_sql = ""
                parameters: list[object] = [threshold]
                if bbox_values:
                    bbox_sql = """
                        AND station_a.lat BETWEEN ? AND ?
                        AND station_a."long" BETWEEN ? AND ?
                        AND station_b.lat BETWEEN ? AND ?
                        AND station_b."long" BETWEEN ? AND ?
                    """
                    south, north, west, east = bbox_values
                    parameters.extend(
                        (south, north, west, east, south, north, west, east)
                    )
                query = f"""
                    SELECT
                        edge.station_one AS station_a_id,
                        station_a.name AS station_a_name,
                        station_a.lat AS station_a_lat,
                        station_a."long" AS station_a_lng,
                        edge.station_two AS station_b_id,
                        station_b.name AS station_b_name,
                        station_b.lat AS station_b_lat,
                        station_b."long" AS station_b_lng,
                        edge.number_to_one + edge.number_to_from AS ride_count
                    FROM connections AS edge
                    JOIN stations AS station_a ON station_a.id = edge.station_one
                    JOIN stations AS station_b ON station_b.id = edge.station_two
                    WHERE edge.number_to_one + edge.number_to_from >= ?
                      AND station_a.lat BETWEEN -90 AND 90
                      AND station_a."long" BETWEEN -180 AND 180
                      AND station_b.lat BETWEEN -90 AND 90
                      AND station_b."long" BETWEEN -180 AND 180
                      {bbox_sql}
                    ORDER BY ride_count DESC, edge.station_one, edge.station_two
                    LIMIT ? OFFSET ?
                """
                rows = self._load_rows(
                    query,
                    (*parameters, limit + 1, offset),
                )
            else:
                if bbox_values:
                    south, north, west, east = bbox_values
                    ride_clauses.extend(
                        (
                            "ss.lat BETWEEN ? AND ?",
                            'ss."long" BETWEEN ? AND ?',
                            "es.lat BETWEEN ? AND ?",
                            'es."long" BETWEEN ? AND ?',
                        )
                    )
                    values.extend(
                        (south, north, west, east, south, north, west, east)
                    )
                query = f"""
            WITH normalized_rides AS (
                SELECT
                    CASE WHEN r.start_id < r.end_id
                         THEN r.start_id ELSE r.end_id
                    END AS station_a_id,
                    CASE WHEN r.start_id < r.end_id
                         THEN ss.name ELSE es.name
                    END AS station_a_name,
                    CASE WHEN r.start_id < r.end_id
                         THEN ss.lat ELSE es.lat
                    END AS station_a_lat,
                    CASE WHEN r.start_id < r.end_id
                         THEN ss."long" ELSE es."long"
                    END AS station_a_lng,
                    CASE WHEN r.start_id < r.end_id
                         THEN r.end_id ELSE r.start_id
                    END AS station_b_id,
                    CASE WHEN r.start_id < r.end_id
                         THEN es.name ELSE ss.name
                    END AS station_b_name,
                    CASE WHEN r.start_id < r.end_id
                         THEN es.lat ELSE ss.lat
                    END AS station_b_lat,
                    CASE WHEN r.start_id < r.end_id
                         THEN es."long" ELSE ss."long"
                    END AS station_b_lng
                FROM rides AS r
                JOIN stations AS ss ON ss.id = r.start_id
                JOIN stations AS es ON es.id = r.end_id
                {self._where(ride_clauses + ["r.start_id IS NOT NULL", "r.start_id != ''",
                                              "r.end_id IS NOT NULL", "r.end_id != ''",
                                              "r.start_id != r.end_id"])}
            )
            SELECT
                station_a_id,
                MAX(station_a_name) AS station_a_name,
                AVG(station_a_lat) AS station_a_lat,
                AVG(station_a_lng) AS station_a_lng,
                station_b_id,
                MAX(station_b_name) AS station_b_name,
                AVG(station_b_lat) AS station_b_lat,
                AVG(station_b_lng) AS station_b_lng,
                COUNT(*) AS ride_count
            FROM normalized_rides
            GROUP BY station_a_id, station_b_id
            HAVING COUNT(*) >= ?
               AND AVG(station_a_lat) BETWEEN -90 AND 90
               AND AVG(station_a_lng) BETWEEN -180 AND 180
               AND AVG(station_b_lat) BETWEEN -90 AND 90
               AND AVG(station_b_lng) BETWEEN -180 AND 180
            ORDER BY ride_count DESC, station_a_id, station_b_id
            LIMIT ? OFFSET ?
                """
                rows = self._load_rows(
                    query,
                    (*values, threshold, limit + 1, offset),
                )
        except sqlite3.Error as error:
            print(f"Network query failed: {error}")
            self._api_error(500, "The network query failed.")
            return
        has_more = len(rows) > limit
        self._send_json(
            200,
            {
                "connections": rows[:limit],
                "threshold": threshold,
                "limit": limit,
                "offset": offset,
                "has_more": has_more,
            },
        )

    def _load_rows(
        self,
        query: str,
        parameters: tuple[object, ...],
    ) -> list[dict[str, object]]:
        with self._open_database() as connection:
            return [dict(row) for row in connection.execute(query, parameters)]


class LocalThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Serve the dashboard and local SQLite API on localhost."
    )
    parser.add_argument("--port", type=int, default=8000, help="local server port")
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE,
        help=f"SQLite database (default: {DEFAULT_DATABASE})",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if not 1 <= args.port <= 65535:
        raise SystemExit("error: --port must be between 1 and 65535")

    handler = partial(
        DashboardHandler,
        database_path=args.database.resolve(),
        directory=str(DASHBOARD),
    )
    server = LocalThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"Dashboard: http://127.0.0.1:{args.port}/")
    print(f"SQLite API: http://127.0.0.1:{args.port}/api/")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping local server.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
