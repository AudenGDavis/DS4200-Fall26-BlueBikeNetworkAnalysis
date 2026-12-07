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
        query = """
            WITH station_observations AS (
                SELECT
                    start_station_id AS station_id,
                    start_station_name AS station_name,
                    start_lat AS lat,
                    start_lng AS lng,
                    1 AS start_rides,
                    0 AS end_rides
                FROM rides
                WHERE start_station_id IS NOT NULL AND start_station_id != ''
                UNION ALL
                SELECT
                    end_station_id,
                    end_station_name,
                    end_lat,
                    end_lng,
                    0,
                    1
                FROM rides
                WHERE end_station_id IS NOT NULL AND end_station_id != ''
            )
            SELECT
                station_id,
                station_name,
                AVG(lat) AS lat,
                AVG(lng) AS lng,
                SUM(start_rides) AS departures,
                SUM(end_rides) AS arrivals
            FROM station_observations
            GROUP BY station_id, station_name
            ORDER BY station_name, station_id
        """
        self._query_rows(query, (), "stations")

    def _network(self, query_params: dict[str, list[str]]) -> None:
        raw_limit = query_params.get("limit", ["5000"])[0]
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
            SELECT
                start_station_id AS from_station_id,
                start_station_name AS from_station_name,
                end_station_id AS to_station_id,
                end_station_name AS to_station_name,
                COUNT(*) AS ride_count
            FROM rides
            WHERE start_station_id IS NOT NULL AND start_station_id != ''
              AND end_station_id IS NOT NULL AND end_station_id != ''
            GROUP BY
                start_station_id,
                start_station_name,
                end_station_id,
                end_station_name
            ORDER BY ride_count DESC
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
            with self._open_database() as connection:
                rows = [dict(row) for row in connection.execute(query, parameters)]
        except sqlite3.Error as error:
            print(f"Database query failed: {error}")
            self._api_error(500, "The database query failed.")
            return
        self._send_json(200, {result_key: rows})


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
