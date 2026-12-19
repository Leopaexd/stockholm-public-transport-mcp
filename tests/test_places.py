from datetime import datetime

import pytest

from stockholm_public_transport_mcp.errors import AmbiguousPlace, PlaceNotFound
from stockholm_public_transport_mcp.places import (
    STOCKHOLM,
    choose_location,
    departure_mode_filter,
    gid_from_site_id,
    itd_date,
    itd_time,
    journey_coordinate,
    mot_params,
    normalize_modes,
    parse_coordinates,
    parse_when,
    site_id_from_gid,
)


def test_gid_round_trip_matches_live_slussen_ids():
    assert site_id_from_gid(9091001000009192) == 9192
    assert gid_from_site_id(9192) == 9091001000009192
    assert site_id_from_gid(9091001000000102) == 102


def test_parse_coordinates_is_latitude_then_longitude():
    assert parse_coordinates("59.32032, 18.07245") == (59.32032, 18.07245)
    assert parse_coordinates("Slussen") is None
    with pytest.raises(ValueError, match="latitude"):
        parse_coordinates("120, 18")


def test_journey_coordinate_is_longitude_first():
    assert journey_coordinate(59.32032, 18.07245) == "18.072450:59.320320:WGS84[dd.ddddd]"


def test_parse_when_uses_stockholm_for_naive_and_utc():
    now = datetime(2026, 12, 17, 21, 0, tzinfo=STOCKHOLM)
    clock = parse_when("09:15", now=now)
    assert clock.hour == 9 and clock.minute == 15
    assert clock.tzinfo == STOCKHOLM
    assert itd_date(clock) == "20261217"
    assert itd_time(clock) == "0915"

    zulu = parse_when("2026-12-18T08:00:00Z", now=now)
    assert itd_date(zulu) == "20261218"
    assert itd_time(zulu) == "0900"


def test_normalize_modes_and_mot_flags():
    assert normalize_modes("Metro, buss") == ["METRO", "BUS"]
    flags = mot_params(["METRO"])
    assert flags["incl_mot_2"] == "true"
    assert flags["incl_mot_5"] == "false"
    assert mot_params([]) == {}
    ferry = mot_params(["FERRY"])
    assert ferry["incl_mot_9"] == "true"
    assert ferry["incl_mot_2"] == "false"
    ship = mot_params(["SHIP"])
    assert ship["incl_mot_9"] == "true"
    assert departure_mode_filter(["FERRY"]) == {"FERRY", "SHIP"}
    assert departure_mode_filter(["SHIP"]) == {"FERRY", "SHIP"}
    with pytest.raises(ValueError, match="taxi only"):
        mot_params(["TAXI"])
    mixed = mot_params(["TAXI", "BUS"])
    assert mixed["incl_mot_5"] == "true"
    assert mixed["incl_mot_2"] == "false"
    with pytest.raises(ValueError, match="Unknown transport mode"):
        normalize_modes("helicopter")


def test_choose_location_prefers_exact_slussen_name():
    locations = [
        {"type": "stop", "disassembledName": "Slussen", "id": "9091001000009192", "isBest": True, "matchQuality": 1000},
        {
            "type": "stop",
            "disassembledName": "Slussen (ersättningstrafik)",
            "id": "9091001000009208",
            "isBest": False,
            "matchQuality": 1000,
        },
    ]
    chosen = choose_location(locations, "Slussen")
    assert chosen["id"] == "9091001000009192"


def test_choose_location_rejects_two_exact_names():
    locations = [
        {"type": "stop", "disassembledName": "Centralen", "id": "9091001000001000", "matchQuality": 900},
        {"type": "stop", "disassembledName": "Centralen", "id": "9091001000002000", "matchQuality": 900},
    ]
    with pytest.raises(AmbiguousPlace, match="site 1000"):
        choose_location(locations, "Centralen")


def test_choose_location_empty():
    with pytest.raises(PlaceNotFound):
        choose_location([], "Nowhere")
