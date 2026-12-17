"""Response models returned by the MCP tools."""

from pydantic import BaseModel, Field


class StopMatch(BaseModel):
    """One stop from a name search."""

    name: str
    site_id: int | None = None
    journey_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    locality: str | None = None
    match_quality: int | None = None
    best_match: bool = False
    transport_modes: list[str] = Field(default_factory=list)


class StopSearchResult(BaseModel):
    """Ranked stop matches for a name."""

    query: str
    matches: list[StopMatch] = Field(default_factory=list)
    notice: str | None = None


class SiteRecord(BaseModel):
    """A site from the SL Transport ``/sites`` catalog."""

    id: int
    gid: int
    name: str
    lat: float | None = None
    lon: float | None = None
    abbreviation: str | None = None
    aliases: list[str] = Field(default_factory=list)
    note: str | None = None
    stop_area_ids: list[int] = Field(default_factory=list)


class NearbyStop(BaseModel):
    """A site within a radius of a coordinate."""

    site_id: int
    name: str
    latitude: float
    longitude: float
    distance_meters: int
    walk_minutes: int
    transport_modes: list[str] = Field(default_factory=list)
    note: str | None = None


class NearbyStopsResult(BaseModel):
    """Nearby sites, closest first."""

    latitude: float
    longitude: float
    radius_meters: int
    stops: list[NearbyStop] = Field(default_factory=list)
    notice: str | None = None


class Departure(BaseModel):
    """One departure on a stop board."""

    line: str
    line_group: str | None = None
    transport_mode: str
    destination: str
    direction: str | None = None
    stop_area: str | None = None
    platform: str | None = None
    scheduled: str
    expected: str | None = None
    delay_minutes: int | None = None
    state: str
    display: str | None = None
    cancelled: bool = False
    prediction: str | None = None
    deviations: list[str] = Field(default_factory=list)


class StopDeviation(BaseModel):
    """A disruption attached to the stop rather than one departure."""

    message: str
    consequence: str | None = None
    importance: int | None = None


class DepartureBoard(BaseModel):
    """Live departures for one site."""

    site_id: int
    site_name: str
    forecast_minutes: int
    distance_meters: int | None = None
    departures: list[Departure] = Field(default_factory=list)
    stop_deviations: list[StopDeviation] = Field(default_factory=list)
    message: str | None = None
    error: str | None = None


class NearbyDepartures(BaseModel):
    """Departure boards for the closest sites around a coordinate."""

    latitude: float
    longitude: float
    radius_meters: int
    forecast_minutes: int
    sites: list[DepartureBoard] = Field(default_factory=list)
    notice: str | None = None


class Disruption(BaseModel):
    """One current or future SL disruption message."""

    id: int
    header: str
    details: str
    scope: str | None = None
    transport_modes: list[str] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    stops: list[str] = Field(default_factory=list)
    valid_from: str | None = None
    valid_to: str | None = None
    importance: int | None = None
    url: str | None = None


class DisruptionReport(BaseModel):
    """Disruptions matching the caller's filters."""

    total: int
    disruptions: list[Disruption] = Field(default_factory=list)


class JourneyLeg(BaseModel):
    """One ride or walk in a journey."""

    mode: str
    line: str | None = None
    headsign: str | None = None
    from_stop: str
    from_platform: str | None = None
    to_stop: str
    to_platform: str | None = None
    departure_planned: str | None = None
    departure_expected: str | None = None
    arrival_planned: str | None = None
    arrival_expected: str | None = None
    duration_minutes: int
    distance_meters: int | None = None
    notes: list[str] = Field(default_factory=list)


class JourneyOption(BaseModel):
    """One journey proposal."""

    duration_minutes: int
    scheduled_duration_minutes: int | None = None
    departure: str | None = None
    arrival: str | None = None
    changes: int
    legs: list[JourneyLeg] = Field(default_factory=list)


class JourneyPlan(BaseModel):
    """Journey proposals between two resolved places."""

    origin: str
    destination: str
    via: str | None = None
    journeys: list[JourneyOption] = Field(default_factory=list)
    notices: list[str] = Field(default_factory=list)
