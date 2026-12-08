import csv
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from scripts.local_server import DashboardHandler
from scripts.data_pipeline import build_database


RIDE_HEADERS = [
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
]


def write_rides(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(RIDE_HEADERS)
        writer.writerows(rows)


class DataPipelineTests(unittest.TestCase):
    def test_builds_tables_and_merges_nearby_stations_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir) / "data"
            data_dir.mkdir()
            newest_file = data_dir / "202502-rides.csv"
            older_file = data_dir / "202501-rides.csv"
            database = Path(temp_dir) / "build" / "rides.sqlite"
            write_rides(
                newest_file,
                [
                    [
                        "ride-1", "electric_bike", "2025-02-01 10:00:00",
                        "2025-02-01 10:10:00", "New Station", "new", "Destination",
                        "dest", "42.0", "-71.0", "42.002", "-71.0", "member",
                    ],
                    [
                        "ride-2", "", "2025-02-02 10:00:00", "2025-02-02 10:10:00",
                        "Classic Station", "classic", "Destination", "dest",
                        "42.01", "-71.0", "42.002", "-71.0", "casual",
                    ],
                ],
            )
            write_rides(
                older_file,
                [[
                    "ride-3", "docked_bike", "2025-01-01 10:00:00",
                    "2025-01-01 10:10:00", "Old Station", "old", "Destination",
                    "dest", "42.0001", "-71.0", "42.002", "-71.0", "Subscriber",
                ]],
            )

            progress = StringIO()
            with redirect_stderr(progress):
                totals = build_database(data_dir, database)

            self.assertEqual(totals["rides_written"], 3)
            self.assertEqual(totals["stations_written"], 3)
            self.assertEqual(progress.getvalue().count("Processed "), 2)
            with sqlite3.connect(database) as connection:
                stations = connection.execute(
                    'SELECT id, name, "long", lat FROM stations ORDER BY id'
                ).fetchall()
                rides = connection.execute(
                    "SELECT start_id, bike_type, zip_code, gender, birth_year, member_type "
                    "FROM rides ORDER BY start_time"
                ).fetchall()

            self.assertEqual(
                stations,
                [
                    ("classic", "Classic Station", -71.0, 42.01),
                    ("dest", "Destination", -71.0, 42.002),
                    ("new", "New Station", -71.0, 42.0),
                ],
            )
            self.assertEqual(
                rides,
                [
                    ("new", "classic", None, None, 0, "member"),
                    ("new", "electric", None, None, 0, "member"),
                    ("classic", "classic", None, None, 0, "casual"),
                ],
            )

    def test_csv_argument_limits_input_to_that_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir) / "data"
            data_dir.mkdir()
            selected = data_dir / "202501-rides.csv"
            other = data_dir / "202502-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            row = [
                "ride", "classic_bike", "2025-01-01 10:00:00",
                "2025-01-01 10:10:00", "Start", "start", "End", "end",
                "42.0", "-71.0", "42.01", "-71.0", "member",
            ]
            write_rides(selected, [row])
            write_rides(other, [row])

            progress = StringIO()
            with redirect_stderr(progress):
                totals = build_database(selected, database)

            self.assertEqual(totals["rides_written"], 1)
            self.assertEqual(progress.getvalue(), "")
            with sqlite3.connect(database) as connection:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM rides").fetchone()[0],
                    1,
                )

    def test_imports_station_snapshot_and_legacy_ride_schema(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir) / "data"
            data_dir.mkdir()
            stations_file = data_dir / "Hubway_Stations_as_of_July_2017.csv"
            with stations_file.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(
                    ["Station ID", "Station", "Latitude", "Longitude", "Municipality"]
                )
                writer.writerow(["A1", "Snapshot Station", "42.0", "-71.0", "Boston"])
            rides_file = data_dir / "hubway_Trips_2011.csv"
            with rides_file.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(
                    [
                        "Duration", "Start date", "End date", "Start station number",
                        "Start station name", "End station number", "End station name",
                        "Bike number", "Member type", "Zip code", "Gender",
                    ]
                )
                writer.writerow(
                    [
                        "600", "1/1/2011 10:00", "1/1/2011 10:10", "A1",
                        "Historical name", "A2", "No location", "B123", "Member",
                        "NULL", "",
                    ]
                )
            database = Path(temp_dir) / "rides.sqlite"

            build_database(data_dir, database)

            with sqlite3.connect(database) as connection:
                stations = connection.execute(
                    'SELECT id, name, "long", lat FROM stations ORDER BY id'
                ).fetchall()
                ride = connection.execute(
                    "SELECT start_id, bike_number, member_type, bike_type, zip_code, "
                    "gender, birth_year FROM rides"
                ).fetchone()
            self.assertEqual(
                stations,
                [
                    ("A1", "Snapshot Station", -71.0, 42.0),
                    ("A2", "No location", None, None),
                ],
            )
            self.assertEqual(ride, ("A1", "B123", "member", "classic", None, None, 0))

    def test_treats_backslash_n_as_missing_value(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "202501-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            with source.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(RIDE_HEADERS + ["birth year", "gender", "postal code"])
                writer.writerow(
                    [
                        "ride", "classic_bike", "2025-01-01 10:00:00",
                        "2025-01-01 10:10:00", "Start", "start", "End", "end",
                        "42.0", "-71.0", "42.01", "-71.0", "member",
                        r"\N", r"\N", r"\N",
                    ]
                )

            build_database(source, database)

            with sqlite3.connect(database) as connection:
                ride = connection.execute(
                    "SELECT birth_year, gender, zip_code FROM rides"
                ).fetchone()
            self.assertEqual(ride, (0, None, None))

    def test_normalizes_gender_codes_to_lowercase_labels(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "202501-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            rows = []
            for index, gender in enumerate(["1", "2", "0", "Male", "Female", "other"]):
                rows.append(
                    [
                        f"ride-{index}", "classic_bike",
                        f"2025-01-01 10:0{index}:00", "2025-01-01 10:10:00",
                        "Start", "start", "End", "end", "42.0", "-71.0",
                        "42.01", "-71.0", "member", gender,
                    ]
                )
            with source.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(RIDE_HEADERS + ["gender"])
                writer.writerows(rows)

            build_database(source, database)

            with sqlite3.connect(database) as connection:
                genders = connection.execute(
                    "SELECT gender FROM rides ORDER BY start_time"
                ).fetchall()
            self.assertEqual(
                genders,
                [("male",), ("female",), (None,), ("male",), ("female",), (None,)],
            )

    def test_dashboard_queries_use_new_tables(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir) / "data"
            data_dir.mkdir()
            source = data_dir / "202501-rides.csv"
            write_rides(
                source,
                [[
                    "ride", "classic_bike", "2025-01-01 10:00:00",
                    "2025-01-01 10:10:00", "Start", "start", "End", "end",
                    "42.0", "-71.0", "42.01", "-71.0", "member",
                ]],
            )
            database = Path(temp_dir) / "rides.sqlite"
            build_database(source, database)

            handler = object.__new__(DashboardHandler)
            handler.database_path = database
            responses: list[tuple[int, dict[str, object]]] = []
            handler._send_json = lambda status, payload: responses.append((status, payload))
            handler._stations({})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["stations"]), 2)

            handler._network({"limit": ["10"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(responses[-1][1]["connections"][0]["ride_count"], 1)

    def test_server_filters_rides_and_stations_and_applies_network_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "202501-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            write_rides(
                source,
                [
                    [
                        "ride-1", "classic_bike", "2025-01-01 10:00:00",
                        "2025-01-01 10:10:00", "North Start", "start", "End",
                        "end", "42.0", "-71.0", "42.01", "-71.0", "member",
                    ],
                    [
                        "ride-2", "electric_bike", "2025-02-01 10:00:00",
                        "2025-02-01 10:10:00", "North Start", "start", "End",
                        "end", "42.0", "-71.0", "42.01", "-71.0", "casual",
                    ],
                    [
                        "ride-3", "classic_bike", "2025-02-01 11:00:00",
                        "2025-02-01 11:10:00", "Other", "other", "End",
                        "end", "42.02", "-71.0", "42.01", "-71.0", "member",
                    ],
                ],
            )
            build_database(source, database)
            handler = object.__new__(DashboardHandler)
            handler.database_path = database
            responses: list[tuple[int, dict[str, object]]] = []
            handler._send_json = lambda status, payload: responses.append((status, payload))

            handler._rides(
                {
                    "start_time_from": ["2025-02-01"],
                    "member_type": ["casual"],
                    "start_min_lat": ["41.9"],
                    "start_max_lat": ["42.1"],
                    "limit": ["1"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["rides"]), 1)
            self.assertFalse(responses[-1][1]["has_more"])
            self.assertEqual(responses[-1][1]["rides"][0]["bike_type"], "electric")

            handler._rides({"start_time_to": ["2025-02-01"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["rides"]), 3)

            handler._rides({"gender": ["null"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["rides"]), 3)
            self.assertTrue(
                all(ride["gender"] is None for ride in responses[-1][1]["rides"])
            )

            handler._stations({"name": ["North"], "min_lat": ["41.9"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(
                [station["station_id"] for station in responses[-1][1]["stations"]],
                ["start"],
            )

            handler._stations({"name": ["North"], "member_type": ["member"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(responses[-1][1]["stations"][0]["departures"], 1)

            handler._network({"threshold": ["2"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["connections"]), 1)
            self.assertEqual(responses[-1][1]["connections"][0]["ride_count"], 2)

            handler._rides({"limit": ["0"]})
            self.assertEqual(responses[-1], (400, {"error": "limit must be between 1 and 10000."}))


if __name__ == "__main__":
    unittest.main()
