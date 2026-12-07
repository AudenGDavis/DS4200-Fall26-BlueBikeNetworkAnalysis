#!/usr/bin/env python3
"""Serve the local dashboard and read-only SQLite data API."""

from __future__ import annotations

import argparse
import json
import sqlite3
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"
DEFAULT_DATABASE = ROOT / "build" / "bluebikes.sqlite"
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
MAX_NETWORK_LIMIT = 20_000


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
            self._stations()
        elif request.path == "/api/network":
            self._network(parse_qs(request.query))
        else:
            self._api_error(404, "Unknown API endpoint.")

    def _health(self) -> None:
        try:
            with self._open_database() as connection:
                connection.execute("SELECT 1 FROM rides LIMIT 1").fetchone()
        except sqlite3.Error as error:
            print(f"Database health check failed: {error}")
            self._api_error(
                503,
                "Could not open the rides database. Create it with "
                "'./pipeline to-sqlite --input build/rides.csv "
                "--output build/bluebikes.sqlite'.",
            )
            return
        self._send_json(200, {"status": "ok"})

    def _stations(self) -> None:
        month_expression = """
            CASE
                WHEN substr(started_at, 5, 1) = '-'
                    THEN CAST(substr(started_at, 6, 2) AS INTEGER)
                WHEN instr(started_at, '/') > 0
                    THEN CAST(
                        substr(started_at, 1, instr(started_at, '/') - 1)
                        AS INTEGER
                    )
                ELSE NULL
            END
        """
        query = f"""
            WITH station_observations AS (
                SELECT
                    CASE side.is_start
                        WHEN 1 THEN start_station_id ELSE end_station_id
                    END AS station_id,
                    CASE side.is_start
                        WHEN 1 THEN start_station_name ELSE end_station_name
                    END AS station_name,
                    CASE side.is_start
                        WHEN 1 THEN
                            CASE
                                WHEN start_lat BETWEEN -90 AND 90
                                 AND start_lng BETWEEN -180 AND 180 THEN start_lat
                            END
                        ELSE
                            CASE
                                WHEN end_lat BETWEEN -90 AND 90
                                 AND end_lng BETWEEN -180 AND 180 THEN end_lat
                            END
                    END AS lat,
                    CASE side.is_start
                        WHEN 1 THEN
                            CASE
                                WHEN start_lat BETWEEN -90 AND 90
                                 AND start_lng BETWEEN -180 AND 180 THEN start_lng
                            END
                        ELSE
                            CASE
                                WHEN end_lat BETWEEN -90 AND 90
                                 AND end_lng BETWEEN -180 AND 180 THEN end_lng
                            END
                    END AS lng,
                    {month_expression} AS ride_month,
                    side.is_start AS start_rides,
                    1 - side.is_start AS end_rides
                FROM rides
                CROSS JOIN (
                    SELECT 1 AS is_start UNION ALL SELECT 0
                ) AS side
                WHERE (side.is_start = 1 AND start_station_id IS NOT NULL
                       AND start_station_id != '')
                   OR (side.is_start = 0 AND end_station_id IS NOT NULL
                       AND end_station_id != '')
            )
            SELECT
                station_id,
                station_name,
                AVG(lat) AS lat,
                AVG(lng) AS lng,
                SUM(start_rides) AS departures,
                SUM(end_rides) AS arrivals,
                SUM(start_rides + end_rides) AS total_rides,
                SUM(
                    CASE WHEN ride_month IN (12, 1, 2)
                    THEN start_rides + end_rides ELSE 0 END
                ) AS winter_rides,
                SUM(
                    CASE WHEN ride_month BETWEEN 1 AND 12
                    THEN start_rides + end_rides ELSE 0 END
                ) AS seasonal_rides
            FROM station_observations
            GROUP BY station_id, station_name
            HAVING AVG(lat) IS NOT NULL AND AVG(lng) IS NOT NULL
            ORDER BY station_name, station_id
        """
        self._query_rows(query, (), "stations")

    def _network(self, query_params: dict[str, list[str]]) -> None:
        raw_limit = query_params.get("limit", [str(MAX_NETWORK_LIMIT)])[0]
        try:
            limit = int(raw_limit)
        except ValueError:
            self._api_error(400, "The limit must be an integer.")
            return
        if not 1 <= limit <= MAX_NETWORK_LIMIT:
            self._api_error(
                400,
                f"The limit must be between 1 and {MAX_NETWORK_LIMIT}.",
            )
            return

        query = """
            WITH normalized_rides AS (
                SELECT
                    CASE WHEN start_station_id < end_station_id
                         THEN start_station_id ELSE end_station_id
                    END AS station_a_id,
                    CASE WHEN start_station_id < end_station_id
                         THEN start_station_name ELSE end_station_name
                    END AS station_a_name,
                    CASE WHEN start_station_id < end_station_id THEN
                        CASE WHEN start_lat BETWEEN -90 AND 90
                                  AND start_lng BETWEEN -180 AND 180
                             THEN start_lat END
                    ELSE
                        CASE WHEN end_lat BETWEEN -90 AND 90
                                  AND end_lng BETWEEN -180 AND 180
                             THEN end_lat END
                    END AS station_a_lat,
                    CASE WHEN start_station_id < end_station_id THEN
                        CASE WHEN start_lat BETWEEN -90 AND 90
                                  AND start_lng BETWEEN -180 AND 180
                             THEN start_lng END
                    ELSE
                        CASE WHEN end_lat BETWEEN -90 AND 90
                                  AND end_lng BETWEEN -180 AND 180
                             THEN end_lng END
                    END AS station_a_lng,
                    CASE WHEN start_station_id < end_station_id
                         THEN end_station_id ELSE start_station_id
                    END AS station_b_id,
                    CASE WHEN start_station_id < end_station_id
                         THEN end_station_name ELSE start_station_name
                    END AS station_b_name,
                    CASE WHEN start_station_id < end_station_id THEN
                        CASE WHEN end_lat BETWEEN -90 AND 90
                                  AND end_lng BETWEEN -180 AND 180
                             THEN end_lat END
                    ELSE
                        CASE WHEN start_lat BETWEEN -90 AND 90
                                  AND start_lng BETWEEN -180 AND 180
                             THEN start_lat END
                    END AS station_b_lat,
                    CASE WHEN start_station_id < end_station_id THEN
                        CASE WHEN end_lat BETWEEN -90 AND 90
                                  AND end_lng BETWEEN -180 AND 180
                             THEN end_lng END
                    ELSE
                        CASE WHEN start_lat BETWEEN -90 AND 90
                                  AND start_lng BETWEEN -180 AND 180
                             THEN start_lng END
                    END AS station_b_lng
                FROM rides
                WHERE start_station_id IS NOT NULL AND start_station_id != ''
                  AND end_station_id IS NOT NULL AND end_station_id != ''
                  AND start_station_id != end_station_id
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
            HAVING AVG(station_a_lat) BETWEEN -90 AND 90
               AND AVG(station_a_lng) BETWEEN -180 AND 180
               AND AVG(station_b_lat) BETWEEN -90 AND 90
               AND AVG(station_b_lng) BETWEEN -180 AND 180
            ORDER BY ride_count DESC, station_a_id, station_b_id
            LIMIT ?
        """
        self._query_rows(query, (limit,), "connections")

    def _query_rows(
        self,
        query: str,
        parameters: tuple[object, ...],
        result_key: str,
    ) -> None:
        try:
            rows = self._load_rows(query, parameters)
        except sqlite3.Error as error:
            print(f"Database query failed: {error}")
            self._api_error(500, "The database query failed.")
            return
        self._send_json(200, {result_key: rows})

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
