import csv
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from scripts.local_server import DashboardHandler
from scripts.data_pipeline import build_database, build_parser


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
                station_connections = connection.execute(
                    "SELECT station_one, station_two, number_to_one, number_to_from "
                    "FROM connections ORDER BY station_one, station_two"
                ).fetchall()
                connection_columns = [
                    row[1] for row in connection.execute("PRAGMA table_info(connections)")
                ]
                has_network_edges = connection.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'network_edges'"
                ).fetchone()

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
            self.assertEqual(
                station_connections,
                [("classic", "dest", 1, 0), ("dest", "new", 0, 2)],
            )
            self.assertEqual(
                connection_columns,
                ["station_one", "station_two", "number_to_one", "number_to_from"],
            )
            self.assertIsNone(has_network_edges)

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

    def test_multiple_csv_paths_are_compiled_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir) / "data"
            data_dir.mkdir()
            older = data_dir / "202501-rides.csv"
            newer = data_dir / "202502-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            write_rides(
                older,
                [[
                    "ride-old", "classic_bike", "2025-01-01 10:00:00",
                    "2025-01-01 10:10:00", "Old Station", "shared", "Destination",
                    "dest", "42.0", "-71.0", "42.01", "-71.0", "member",
                ]],
            )
            write_rides(
                newer,
                [[
                    "ride-new", "classic_bike", "2025-02-01 10:00:00",
                    "2025-02-01 10:10:00", "New Station", "shared", "Destination",
                    "dest", "42.0", "-71.0", "42.01", "-71.0", "member",
                ]],
            )

            args = build_parser().parse_args(
                [
                    "--to-sql",
                    str(older),
                    str(newer),
                    "--output",
                    str(database),
                ]
            )
            progress = StringIO()
            with redirect_stderr(progress):
                totals = build_database(args.inputs, args.output)

            self.assertEqual(totals["rides_written"], 2)
            self.assertEqual(progress.getvalue().count("Processed "), 2)
            with sqlite3.connect(database) as connection:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM rides").fetchone()[0],
                    2,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT name FROM stations WHERE id = 'shared'"
                    ).fetchone()[0],
                    "New Station",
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

            handler._connections({"station_one": ["end"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(
                responses[-1][1]["connections"],
                [
                    {
                        "station_one": "end",
                        "station_two": "start",
                        "number_to_one": 0,
                        "number_to_from": 1,
                    }
                ],
            )

    def test_playback_histograms_and_ride_queries_use_time_index(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "202501-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            write_rides(
                source,
                [
                    [
                        "ride-1", "classic_bike", "2025-01-01 09:10:00",
                        "2025-01-01 09:20:00", "Station A", "A", "Station B",
                        "B", "42.0", "-71.0", "42.01", "-71.0", "member",
                    ],
                    [
                        "ride-2", "classic_bike", "2025-01-01 09:40:00",
                        "2025-01-01 09:50:00", "Station A", "A", "Station B",
                        "B", "42.0", "-71.0", "42.01", "-71.0", "member",
                    ],
                    [
                        "ride-3", "classic_bike", "2025-01-01 10:15:00",
                        "2025-01-01 10:25:00", "Station B", "B", "Station A",
                        "A", "42.01", "-71.0", "42.0", "-71.0", "member",
                    ],
                    [
                        "ride-4", "classic_bike", "2025-01-02 09:35:00",
                        "2025-01-02 09:45:00", "Station A", "A", "Station B",
                        "B", "42.0", "-71.0", "42.01", "-71.0", "member",
                    ],
                    [
                        "ride-5", "classic_bike", "2025-02-01 09:00:00",
                        "2025-02-01 09:10:00", "Station B", "B", "Station A",
                        "A", "42.01", "-71.0", "42.0", "-71.0", "member",
                    ],
                ],
            )
            build_database(source, database)

            handler = object.__new__(DashboardHandler)
            handler.database_path = database
            responses: list[tuple[int, dict[str, object]]] = []
            handler._send_json = lambda status, payload: responses.append((status, payload))
            original_load_rows = handler._load_rows
            captured_queries: list[tuple[str, tuple[object, ...]]] = []

            def capture_query(
                query: str,
                parameters: tuple[object, ...],
            ) -> list[dict[str, object]]:
                captured_queries.append((query, parameters))
                return original_load_rows(query, parameters)

            handler._load_rows = capture_query
            handler._playback_bins({"level": ["month"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(
                responses[-1][1]["bins"],
                [
                    {"key": "2025-01", "label": "2025-01", "count": 4},
                    {"key": "2025-02", "label": "2025-02", "count": 1},
                ],
            )

            handler._playback_bins({"level": ["day"], "month": ["2025-01"]})
            january_days = responses[-1][1]["bins"]
            self.assertEqual(january_days[0], {
                "key": "2025-01-01",
                "label": "1",
                "count": 3,
            })
            self.assertEqual(january_days[1]["count"], 1)
            self.assertEqual(len(january_days), 31)

            handler._playback_bins({"level": ["hour"], "date": ["2025-01-01"]})
            hours = responses[-1][1]["bins"]
            self.assertEqual(hours[9], {
                "key": "09",
                "label": "9 AM",
                "count": 2,
            })
            self.assertEqual(hours[10]["count"], 1)
            self.assertEqual(len(hours), 24)

            histogram_query, histogram_parameters = captured_queries[-1]
            with sqlite3.connect(database) as connection:
                connection.create_function("normalized_timestamp", 1, lambda value: value)
                plan = connection.execute(
                    f"EXPLAIN QUERY PLAN {histogram_query}",
                    histogram_parameters,
                ).fetchall()
            self.assertTrue(
                any("rides_start_time_idx" in row[3] for row in plan),
                plan,
            )

            handler._rides(
                {
                    "start_time_from": ["2025-01-01 09:00:00"],
                    "start_time_to": ["2025-01-01 09:59:59.999999"],
                    "limit": ["10000"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["rides"]), 2)
            ride_query, ride_parameters = captured_queries[-1]
            with sqlite3.connect(database) as connection:
                ride_plan = connection.execute(
                    f"EXPLAIN QUERY PLAN {ride_query}",
                    ride_parameters,
                ).fetchall()
            self.assertTrue(
                any("rides_start_time_idx" in row[3] for row in ride_plan),
                ride_plan,
            )

            handler._rides(
                {
                    "start_time_from": ["2014-01-01"],
                    "start_time_to": ["2025-01-01"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["rides"]), 3)
            self.assertIn(
                "normalized_timestamp(r.start_time)",
                captured_queries[-1][0],
            )

    def test_network_adds_both_directional_connection_counts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "202501-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            write_rides(
                source,
                [
                    [
                        "ride-1", "classic_bike", "2025-01-01 10:00:00",
                        "2025-01-01 10:10:00", "Station A", "A", "Station B",
                        "B", "42.0", "-71.0", "42.01", "-71.0", "member",
                    ],
                    [
                        "ride-2", "classic_bike", "2025-01-01 11:00:00",
                        "2025-01-01 11:10:00", "Station B", "B", "Station A",
                        "A", "42.01", "-71.0", "42.0", "-71.0", "member",
                    ],
                ],
            )
            build_database(source, database)

            handler = object.__new__(DashboardHandler)
            handler.database_path = database
            responses: list[tuple[int, dict[str, object]]] = []
            handler._send_json = lambda status, payload: responses.append((status, payload))

            handler._connections({})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(
                responses[-1][1]["connections"],
                [
                    {
                        "station_one": "A",
                        "station_two": "B",
                        "number_to_one": 1,
                        "number_to_from": 1,
                    }
                ],
            )

            handler._network({"threshold": ["2"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["connections"]), 1)
            self.assertEqual(responses[-1][1]["connections"][0]["ride_count"], 2)

    def test_network_date_range_uses_start_time_index(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "202501-rides.csv"
            database = Path(temp_dir) / "rides.sqlite"
            write_rides(
                source,
                [
                    [
                        "ride-1", "classic_bike", "2025-01-15 10:00:00",
                        "2025-01-15 10:10:00", "Station A", "A", "Station B",
                        "B", "42.0", "-71.0", "42.01", "-71.0", "member",
                    ],
                    [
                        "ride-2", "classic_bike", "2025-02-01 10:00:00",
                        "2025-02-01 10:10:00", "Station B", "B", "Station A",
                        "A", "42.01", "-71.0", "42.0", "-71.0", "member",
                    ],
                ],
            )
            build_database(source, database)

            handler = object.__new__(DashboardHandler)
            handler.database_path = database
            responses: list[tuple[int, dict[str, object]]] = []
            handler._send_json = lambda status, payload: responses.append((status, payload))
            original_load_rows = handler._load_rows
            captured_queries: list[tuple[str, tuple[object, ...]]] = []

            def capture_query(
                query: str,
                parameters: tuple[object, ...],
            ) -> list[dict[str, object]]:
                if "WITH normalized_rides AS" in query:
                    captured_queries.append((query, parameters))
                return original_load_rows(query, parameters)

            handler._load_rows = capture_query
            handler._network(
                {
                    "start_time_from": ["2025-01-01"],
                    "start_time_to": ["2025-01-31"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(
                responses[-1][1]["connections"][0]["ride_count"],
                1,
            )

            query, parameters = captured_queries[-1]
            with sqlite3.connect(database) as connection:
                plan = connection.execute(
                    f"EXPLAIN QUERY PLAN {query}",
                    parameters,
                ).fetchall()
            self.assertTrue(
                any("rides_start_time_idx" in row[3] for row in plan),
                plan,
            )

            handler._network(
                {
                    "start_time_from": ["2014-01-01"],
                    "start_time_to": ["2025-01-31"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            self.assertIn("normalized_timestamp(r.start_time)", captured_queries[-1][0])
            self.assertEqual(
                responses[-1][1]["connections"][0]["ride_count"],
                1,
            )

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

            handler._station_counts({})
            self.assertEqual(responses[-1][0], 200)
            start_station = next(
                station
                for station in responses[-1][1]["stations"]
                if station["station_id"] == "start"
            )
            self.assertEqual(start_station["departures"], 2)
            self.assertEqual(start_station["arrivals"], 0)

            handler._station_counts(
                {
                    "start_time_from": ["2025-02-01"],
                    "start_time_to": ["2025-02-28"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            start_station = next(
                station
                for station in responses[-1][1]["stations"]
                if station["station_id"] == "start"
            )
            self.assertEqual(start_station["departures"], 1)

            handler._network({"threshold": ["2"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["connections"]), 1)
            self.assertEqual(responses[-1][1]["connections"][0]["ride_count"], 2)

            handler._network({"threshold": ["2"], "bike_type": ["classic"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(responses[-1][1]["connections"], [])

            handler._network(
                {
                    "threshold": ["1"],
                    "bbox_south": ["41.99"],
                    "bbox_north": ["42.015"],
                    "bbox_west": ["-71.01"],
                    "bbox_east": ["-70.99"],
                }
            )
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["connections"]), 1)
            self.assertEqual(responses[-1][1]["connections"][0]["ride_count"], 2)

            handler._network({"threshold": ["2"]})
            self.assertEqual(responses[-1][0], 200)
            self.assertEqual(len(responses[-1][1]["connections"]), 1)
            self.assertEqual(responses[-1][1]["connections"][0]["ride_count"], 2)

            handler._network({"bbox_south": ["42"]})
            self.assertEqual(
                responses[-1],
                (400, {"error": "All four bbox parameters must be supplied together."}),
            )

            handler._rides({"limit": ["0"]})
            self.assertEqual(responses[-1], (400, {"error": "limit must be between 1 and 10000."}))


if __name__ == "__main__":
    unittest.main()
