from datetime import datetime

from stockholm_public_transport_mcp.formatting import (
    delay_minutes,
    present_departures,
    present_deviations,
    present_journeys,
    present_search,
)
from stockholm_public_transport_mcp.places import STOCKHOLM


def test_delay_rounds_half_up_and_keeps_timezone():
    assert delay_minutes("2026-12-17T22:27:00", "2026-12-17T22:31:30") == 5
    assert delay_minutes("2026-12-17T22:31:00", "2026-12-17T22:30:00") == -1


def test_departures_keep_delay_cancellation_and_drop_departed():
    now = datetime(2026, 12, 17, 22, 30, tzinfo=STOCKHOLM)
    payload = {
        "departures": [
            {
                "destination": "Sofia",
                "direction": "Sofia",
                "state": "EXPECTED",
                "display": "5 min",
                "scheduled": "2026-12-17T22:27:00",
                "expected": "2026-12-17T22:31:30",
                "stop_area": {"name": "Slussen", "type": "BUSTERM"},
                "stop_point": {"name": "Slussen", "designation": "G"},
                "line": {
                    "id": 57,
                    "designation": "57",
                    "transport_mode": "BUS",
                    "group_of_lines": "Stombuss",
                },
                "journey": {"state": "NORMALPROGRESS", "prediction_state": "NORMAL"},
                "deviations": [],
            },
            {
                "destination": "Odenplan",
                "state": "CANCELLED",
                "display": "22:48",
                "scheduled": "2026-12-17T22:48:00",
                "expected": "2026-12-17T22:48:00",
                "stop_point": {"designation": "1"},
                "line": {
                    "id": 19,
                    "designation": "19",
                    "transport_mode": "METRO",
                    "group_of_lines": "Tunnelbanans gröna linje",
                },
                "journey": {"state": "CANCELLED"},
                "deviations": [{"importance_level": 7, "consequence": "CANCELLED", "message": "Inställd"}],
            },
            {
                "destination": "Gone",
                "state": "DEPARTED",
                "scheduled": "2026-12-17T22:20:00",
                "expected": "2026-12-17T22:20:00",
                "line": {"designation": "2", "transport_mode": "BUS"},
                "deviations": [],
            },
        ],
        "stop_deviations": [{"importance_level": 5, "consequence": "INFORMATION", "message": "Läge C är flyttat"}],
    }
    board = present_departures(
        payload,
        site_id=9192,
        site_name="Slussen",
        forecast_minutes=30,
        now=now,
        limit=10,
    )
    assert [item.line for item in board.departures] == ["57", "19"]
    bus = board.departures[0]
    assert bus.delay_minutes == 5
    assert bus.platform == "G"
    assert bus.scheduled.endswith("+01:00")
    metro = board.departures[1]
    assert metro.cancelled is True
    assert metro.deviations == ["CANCELLED: Inställd"]
    assert board.stop_deviations[0].message == "Läge C är flyttat"


def test_search_maps_slussen_gid_to_site_id():
    payload = {
        "locations": [
            {
                "id": "9091001000009192",
                "name": "Stockholm, Slussen",
                "disassembledName": "Slussen",
                "coord": [59.320316, 18.072451],
                "type": "stop",
                "matchQuality": 1000,
                "isBest": True,
                "productClasses": [2, 5, 9],
                "parent": {"name": "Stockholm", "type": "locality"},
            }
        ]
    }
    result = present_search("Slussen", payload, limit=5)
    match = result.matches[0]
    assert match.site_id == 9192
    assert match.latitude == 59.320316
    assert match.longitude == 18.072451
    assert match.transport_modes == ["metro", "bus", "ferry"]
    assert match.locality == "Stockholm"


def test_deviations_prefer_swedish_and_report_total():
    messages = [
        {
            "deviation_case_id": 7,
            "priority": {"importance_level": 8},
            "publish": {"from": "2026-12-17T20:00:00+01:00", "upto": "2026-12-18T00:00:00+01:00"},
            "message_variants": [
                {"header": "English", "details": "Closed", "language": "en"},
                {"header": "Stängt", "details": "Entrén är stängd", "language": "sv", "scope_alias": "Röd linje"},
            ],
            "scope": {
                "lines": [{"id": 19, "designation": "19", "transport_mode": "METRO"}],
                "stop_areas": [{"id": 9192, "name": "Slussen"}],
            },
        },
        {
            "deviation_case_id": 2,
            "priority": {"importance_level": 2},
            "message_variants": [{"header": "Viktigt", "details": "Först", "language": "sv"}],
            "scope": {"lines": [], "stop_areas": []},
        },
    ]
    report = present_deviations(messages, limit=1)
    assert report.total == 2
    assert report.disruptions[0].header == "Stängt"
    assert report.disruptions[0].importance == 8


def test_journey_parses_walk_and_metro_times():
    payload = {
        "systemMessages": [{"type": "error", "text": ""}],
        "journeys": [
            {
                "tripDuration": 180,
                "tripRtDuration": 168,
                "interchanges": 0,
                "legs": [
                    {
                        "duration": 120,
                        "distance": 90,
                        "origin": {"name": "Start", "departureTimePlanned": "2026-12-18T08:00:00Z"},
                        "destination": {"name": "Slussen", "arrivalTimePlanned": "2026-12-18T08:02:00Z"},
                        "transportation": {"product": {"class": 100, "name": "footpath"}},
                    },
                    {
                        "duration": 180,
                        "origin": {
                            "name": "1",
                            "disassembledName": "1",
                            "type": "platform",
                            "parent": {"disassembledName": "Slussen", "name": "Slussen"},
                            "properties": {"platformName": "1"},
                            "departureTimePlanned": "2026-12-18T08:02:00Z",
                            "departureTimeEstimated": "2026-12-18T08:02:30Z",
                        },
                        "destination": {
                            "name": "1",
                            "type": "platform",
                            "parent": {"disassembledName": "T-Centralen"},
                            "properties": {"platformName": "1"},
                            "arrivalTimePlanned": "2026-12-18T08:05:00Z",
                            "arrivalTimeEstimated": "2026-12-18T08:05:24Z",
                        },
                        "transportation": {
                            "disassembledName": "19",
                            "destination": {"name": "Hässelby strand"},
                            "product": {"class": 2, "name": "Metro"},
                        },
                        "infos": [],
                    },
                ],
            }
        ],
    }
    plan = present_journeys(payload, origin="Slussen", destination="T-Centralen")
    assert plan.journeys[0].duration_minutes == 3
    assert plan.journeys[0].changes == 0
    walk, ride = plan.journeys[0].legs
    assert walk.mode == "walk"
    assert walk.distance_meters == 90
    assert walk.line is None
    assert ride.mode == "metro"
    assert ride.line == "19"
    assert ride.from_stop == "Slussen"
    assert ride.from_platform == "1"
    assert ride.headsign == "Hässelby strand"
    assert ride.departure_expected == "2026-12-18T09:02:30+01:00"
    assert plan.notices == []


def test_journey_leg_uses_stop_name_not_locality_parent():
    payload = {
        "journeys": [
            {
                "tripDuration": 240,
                "interchanges": 0,
                "legs": [
                    {
                        "duration": 60,
                        "distance": 80,
                        "origin": {
                            "name": "Stockholm, Slussbrogatan 6",
                            "type": "address",
                            "parent": {"type": "locality", "name": "Stockholm"},
                            "departureTimePlanned": "2026-12-18T08:00:00Z",
                        },
                        "destination": {
                            "name": "Slussen, Stockholm",
                            "disassembledName": "Slussen",
                            "type": "stop",
                            "parent": {"type": "locality", "name": "Stockholm"},
                            "arrivalTimePlanned": "2026-12-18T08:01:00Z",
                        },
                        "transportation": {"product": {"class": 100, "name": "footpath"}},
                    },
                    {
                        "duration": 180,
                        "origin": {
                            "name": "Slussen, Stockholm",
                            "disassembledName": "2",
                            "type": "platform",
                            "parent": {
                                "type": "stop",
                                "name": "Slussen, Stockholm",
                                "disassembledName": "Slussen",
                                "parent": {"type": "locality", "name": "Stockholm"},
                            },
                            "properties": {"platformName": "2"},
                            "departureTimePlanned": "2026-12-18T08:02:00Z",
                        },
                        "destination": {
                            "name": "T-Centralen, Stockholm",
                            "disassembledName": "3",
                            "type": "platform",
                            "parent": {
                                "type": "stop",
                                "name": "T-Centralen, Stockholm",
                                "disassembledName": "T-Centralen",
                                "parent": {"type": "locality", "name": "Stockholm"},
                            },
                            "properties": {"platformName": "3"},
                            "arrivalTimePlanned": "2026-12-18T08:05:00Z",
                        },
                        "transportation": {
                            "disassembledName": "19",
                            "product": {"class": 2, "name": "Metro"},
                            "destination": {"name": "Hässelby strand"},
                        },
                    },
                ],
            }
        ]
    }
    plan = present_journeys(payload, origin="Slussen", destination="T-Centralen")
    walk, ride = plan.journeys[0].legs
    assert walk.from_stop == "Stockholm, Slussbrogatan 6"
    assert walk.to_stop == "Slussen"
    assert ride.from_stop == "Slussen"
    assert ride.from_platform == "2"
    assert ride.to_stop == "T-Centralen"
    assert ride.to_platform == "3"


def test_departures_sort_by_instant_across_dst_fallback():
    # 2026-10-25 is the Stockholm fall-back night. 02:10+01:00 is later than 02:40+02:00.
    now = datetime(2026, 10, 25, 2, 0, tzinfo=STOCKHOLM)
    payload = {
        "departures": [
            {
                "destination": "Later",
                "state": "EXPECTED",
                "scheduled": "2026-10-25T02:10:00+01:00",
                "expected": "2026-10-25T02:10:00+01:00",
                "line": {"designation": "2", "transport_mode": "BUS"},
                "deviations": [],
            },
            {
                "destination": "Earlier",
                "state": "EXPECTED",
                "scheduled": "2026-10-25T02:40:00+02:00",
                "expected": "2026-10-25T02:40:00+02:00",
                "line": {"designation": "1", "transport_mode": "BUS"},
                "deviations": [],
            },
        ]
    }
    board = present_departures(
        payload,
        site_id=9192,
        site_name="Slussen",
        forecast_minutes=120,
        now=now,
        limit=10,
    )
    assert [item.destination for item in board.departures] == ["Earlier", "Later"]
