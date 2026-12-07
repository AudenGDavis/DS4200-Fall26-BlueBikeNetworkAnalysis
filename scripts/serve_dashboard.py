#!/usr/bin/env python3
"""Serve the dashboard on localhost and open it in the default browser.

Map tiles from OpenStreetMap are refused for pages opened straight from disk
(file://), so the dashboard needs to be served over http. Stop with Ctrl+C.

If build/playback.sqlite exists (python3 scripts/data_pipeline.py playback-db),
the server also answers a small read-only API so the Playback view can show
every ride of a chosen day instead of the monthly sample in data/rides.js:

  GET /api/playback/status               is the database there, which days
  GET /api/playback/days?month=YYYY-MM   rides per day in that month
  GET /api/playback/rides?day=YYYY-MM-DD every ride that started that day
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import sqlite3
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"
DEFAULT_DATABASE = ROOT / "build" / "playback.sqlite"
MONTH = re.compile(r"\d{4}-\d{2}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


class DashboardHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: object, database: Path, **kwargs: object) -> None:
        self.database = database
        super().__init__(*args, directory=str(DASHBOARD), **kwargs)

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        if not request.path.startswith("/api/"):
            super().do_GET()
            return
        params = {key: values[0] for key, values in parse_qs(request.query).items()}
        routes = {
            "/api/playback/status": self.playback_status,
            "/api/playback/days": self.playback_days,
            "/api/playback/rides": self.playback_rides,
        }
        route = routes.get(request.path)
        if route is None:
            self.send_json(404, {"error": "Unknown API endpoint."})
            return
        if not self.database.is_file():
            if route == self.playback_status:
                self.send_json(200, {"available": False})
            else:
                self.send_json(503, {"error": "No playback database. Run: python3 scripts/data_pipeline.py playback-db"})
            return
        try:
            route(params)
        except sqlite3.Error as error:
            print(f"Database query failed: {error}")
            self.send_json(500, {"error": "The database query failed."})

    def query(self, sql: str, parameters: tuple[object, ...] = ()) -> list[tuple]:
        # Read-only: the dashboard can never change the database.
        with sqlite3.connect(f"{self.database.as_uri()}?mode=ro", uri=True) as connection:
            return connection.execute(sql, parameters).fetchall()

    def playback_status(self, params: dict[str, str]) -> None:
        meta = dict(self.query("SELECT key, value FROM meta"))
        self.send_json(200, {
            "available": True,
            "firstDay": meta.get("first_day"),
            "lastDay": meta.get("last_day"),
            "rides": int(meta.get("rides_kept", 0)),
        })

    def playback_days(self, params: dict[str, str]) -> None:
        month = params.get("month", "")
        if not MONTH.fullmatch(month):
            self.send_json(400, {"error": "month must be YYYY-MM"})
            return
        rows = self.query(
            "SELECT day, rides FROM days WHERE day >= ? AND day < ? ORDER BY day",
            (f"{month}-01", f"{month}-99"),
        )
        self.send_json(200, {"month": month, "days": rows})

    def playback_rides(self, params: dict[str, str]) -> None:
        day = params.get("day", "")
        if not DAY.fullmatch(day):
            self.send_json(400, {"error": "day must be YYYY-MM-DD"})
            return
        rows = self.query(
            "SELECT start_sec, duration, start_lat, start_lng, end_lat, end_lng, rider, electric "
            "FROM rides WHERE day = ? ORDER BY start_sec",
            (day,),
        )
        self.send_json(200, {
            "day": day,
            "columns": ["startSec", "duration", "startLat", "startLng", "endLat", "endLng", "rider", "electric"],
            "rides": rows,
        })

    def send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8000, help="port to serve on (default: 8000)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE,
                        help=f"playback database (default: {DEFAULT_DATABASE.relative_to(ROOT)})")
    args = parser.parse_args()

    handler = functools.partial(DashboardHandler, database=args.database.resolve())
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        url = f"http://localhost:{args.port}/"
        print(f"Serving {DASHBOARD} at {url} (Ctrl+C to stop)")
        if args.database.is_file():
            print(f"Playback database: {args.database} (every ride per day)")
        else:
            print("No playback database: Playback uses the monthly sample in data/rides.js.")
            print("  Build it with: python3 scripts/data_pipeline.py playback-db")
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")


if __name__ == "__main__":
    main()
