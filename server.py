#!/usr/bin/env python3
"""
SL Transit MCP Server
Provides Stockholm Local Transit (SL) journey planning and real-time information
for daily commute monitoring and journey planning.
"""

import httpx
import json
import os
from datetime import datetime, timedelta
from typing import Literal, Optional, List, Dict, Any
from zoneinfo import ZoneInfo
from pydantic import BaseModel, Field
from fastmcp import FastMCP
from loguru import logger
from functools import lru_cache

# Configure logger
logger.add(
    "logs/sl_transit_mcp.log",
    rotation="1 week",
    retention="1 month",
    level="INFO"
)

# Stockholm timezone
STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")

# SL API configuration - No API keys required
SL_API_KEYS = {
    "transport": None,  # No API key required
    "deviations": None,  # No API key required
    "journey_planner": None  # No API key required
}

# SL API base URLs
SL_API_BASE_URLS = {
    "transport": "https://transport.integration.sl.se/v1",
    "deviations": "https://deviations2.integration.sl.se/v1",
    "journey_planner": "https://journeyplanner.integration.sl.se/v1"
}

# Transport modes mapping
TRANSPORT_MODES = {
    "metro": "METRO",
    "bus": "BUS",
    "train": "TRAIN",
    "tram": "TRAM",
    "ferry": "FERRY",
    "all": None
}

# Initialize FastMCP server
mcp = FastMCP("SL Transit")

# Load configuration
CONFIG_FILE = "sl_transit_config.json"
SAVED_ROUTES = {}
FAVORITE_LOCATIONS = {}

def load_config():
    """Load configuration from file"""
    global SAVED_ROUTES, FAVORITE_LOCATIONS
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
                SAVED_ROUTES = config.get("saved_routes", {})
                FAVORITE_LOCATIONS = config.get("favorite_locations", {})
                logger.info(f"Loaded {len(SAVED_ROUTES)} saved routes and {len(FAVORITE_LOCATIONS)} favorite locations")
        else:
            logger.info("No config file found, using empty configuration")
    except Exception as e:
        logger.error(f"Failed to load config: {e}")
        SAVED_ROUTES = {}
        FAVORITE_LOCATIONS = {}

# Load config on startup
load_config()


# Structured data models
class StopInfo(BaseModel):
    """Information about a transit stop"""
    stop_id: str = Field(description="Unique stop identifier")
    name: str = Field(description="Stop name")
    transport_mode: str = Field(description="Type of transport (metro, bus, train, etc.)")
    distance_meters: Optional[int] = Field(default=None, description="Distance from search point in meters")
    lines: List[str] = Field(default=[], description="Lines serving this stop")
    coordinates: Dict[str, float] = Field(description="Latitude and longitude")


class Departure(BaseModel):
    """Real-time departure information"""
    line: str = Field(description="Line number/name")
    destination: str = Field(description="Final destination")
    departure_time: str = Field(description="Scheduled departure time")
    real_time: Optional[str] = Field(default=None, description="Real-time departure time")
    delay_minutes: Optional[int] = Field(default=None, description="Delay in minutes")
    transport_mode: str = Field(description="Type of transport")
    stop_name: str = Field(description="Stop name")


class JourneyStep(BaseModel):
    """A step in a journey"""
    transport_mode: str = Field(description="Type of transport")
    line: Optional[str] = Field(default=None, description="Line number")
    origin: str = Field(description="Origin stop/station")
    destination: str = Field(description="Destination stop/station")
    departure_time: str = Field(description="Departure time")
    arrival_time: str = Field(description="Arrival time")
    duration_minutes: int = Field(description="Duration of this step in minutes")


class Journey(BaseModel):
    """A complete journey option"""
    total_duration_minutes: int = Field(description="Total journey time in minutes")
    departure_time: str = Field(description="Journey start time")
    arrival_time: str = Field(description="Journey end time")
    steps: List[JourneyStep] = Field(description="Individual steps of the journey")
    changes: int = Field(description="Number of transfers required")


class Deviation(BaseModel):
    """Traffic disruption information"""
    title: str = Field(description="Disruption title")
    description: str = Field(description="Detailed description")
    severity: str = Field(description="Severity level")
    affected_lines: List[str] = Field(default=[], description="Affected transit lines")
    affected_stops: List[str] = Field(default=[], description="Affected stops")
    valid_from: Optional[str] = Field(default=None, description="When disruption started")
    valid_to: Optional[str] = Field(default=None, description="When disruption ends")


# Helper functions
@lru_cache(maxsize=128)
async def make_api_request(api_type: str, endpoint: str, params: Dict[str, Any] = None) -> Dict[str, Any]:
    """Make a cached API request to SL APIs"""
    base_url = SL_API_BASE_URLS[api_type]
    url = f"{base_url}/{endpoint}"
    
    headers = {
        "Accept": "application/json",
        "User-Agent": "SL-Transit-MCP/1.0"
    }
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers, params=params or {})
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as e:
        logger.error(f"API request failed for {api_type}/{endpoint}: {e}")
        raise


def format_time(time_str: str) -> str:
    """Format time string for display"""
    try:
        dt = datetime.fromisoformat(time_str.replace('Z', '+00:00'))
        return dt.astimezone(STOCKHOLM_TZ).strftime("%H:%M")
    except:
        return time_str


def calculate_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Calculate distance between two coordinates in meters"""
    from math import radians, cos, sin, asin, sqrt
    
    # Haversine formula
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
    c = 2 * asin(sqrt(a))
    r = 6371000  # Earth radius in meters
    return int(c * r)


@mcp.tool()
async def find_nearby_stops(
    lat: float,
    lon: float,
    radius_meters: int = 500,
    transport_modes: Optional[List[str]] = None
) -> str:
    """
    Find all public transit stops within a radius of given coordinates.
    
    Args:
        lat: Latitude (WGS84)
        lon: Longitude (WGS84)
        radius_meters: Search radius in meters (default: 500m)
        transport_modes: Filter by modes like "metro", "bus", "train" (default: all)
    
    Returns:
        Formatted list of nearby stops with distances, lines served, and walking times
    """
    try:
        logger.info(f"Finding stops near ({lat}, {lon}) within {radius_meters}m")
        
        # Convert transport modes to API format
        api_modes = []
        if transport_modes:
            for mode in transport_modes:
                if mode in TRANSPORT_MODES and TRANSPORT_MODES[mode]:
                    api_modes.append(TRANSPORT_MODES[mode])
        
        # Make API request to find nearby stops
        params = {
            "lat": lat,
            "lon": lon,
            "radius": radius_meters
        }
        if api_modes:
            params["transportModes"] = ",".join(api_modes)
        
        data = await make_api_request("transport", "stops/nearby", params)
        
        stops = []
        for stop_data in data.get("stops", []):
            stop_lat = stop_data.get("lat")
            stop_lon = stop_data.get("lon")
            distance = calculate_distance(lat, lon, stop_lat, stop_lon)
            
            stop = StopInfo(
                stop_id=stop_data.get("id", ""),
                name=stop_data.get("name", ""),
                transport_mode=stop_data.get("transportMode", "").lower(),
                distance_meters=distance,
                lines=stop_data.get("lines", []),
                coordinates={"lat": stop_lat, "lon": stop_lon}
            )
            stops.append(stop)
        
        # Sort by distance
        stops.sort(key=lambda x: x.distance_meters)
        
        # Format output
        result = f"Found {len(stops)} stops within {radius_meters}m of ({lat}, {lon}):\n\n"
        
        for stop in stops:
            walking_time = stop.distance_meters // 80  # ~80m/min walking speed
            result += f"📍 {stop.name}\n"
            result += f"   Distance: {stop.distance_meters}m (~{walking_time} min walk)\n"
            result += f"   Type: {stop.transport_mode.title()}\n"
            if stop.lines:
                result += f"   Lines: {', '.join(stop.lines)}\n"
            result += f"   Stop ID: {stop.stop_id}\n\n"
        
        return result
        
    except Exception as e:
        logger.error(f"Failed to find nearby stops: {e}")
        return f"Error finding nearby stops: {str(e)}"


@mcp.tool()
async def get_departures_near_location(
    lat: float,
    lon: float,
    radius_meters: int = 300,
    transport_mode: Optional[str] = None,
    time_window_minutes: int = 30
) -> str:
    """
    Get upcoming departures from all stops near given coordinates.
    
    Args:
        lat: Latitude (WGS84)
        lon: Longitude (WGS84)
        radius_meters: Search radius in meters (default: 300m)
        transport_mode: Filter by mode like "metro", "bus", "train" (default: all)
        time_window_minutes: How far ahead to look for departures (default: 30 min)
    
    Returns:
        Formatted list of upcoming departures from nearby stops
    """
    try:
        logger.info(f"Getting departures near ({lat}, {lon}) within {radius_meters}m")
        
        # First find nearby stops
        nearby_stops = await find_nearby_stops(lat, lon, radius_meters, [transport_mode] if transport_mode else None)
        
        # Get departures for each stop
        all_departures = []
        
        # This would need to be implemented based on actual SL API structure
        # For now, return a placeholder response
        result = f"Upcoming departures within {radius_meters}m of ({lat}, {lon}):\n\n"
        result += "⚠️ Departure lookup not yet implemented - requires SL API documentation\n"
        result += f"Would show departures from nearby stops for the next {time_window_minutes} minutes\n"
        
        return result
        
    except Exception as e:
        logger.error(f"Failed to get departures: {e}")
        return f"Error getting departures: {str(e)}"


@mcp.tool()
async def plan_journey_by_coordinates(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    departure_time: Optional[str] = None,
    transport_modes: Optional[List[str]] = None
) -> str:
    """
    Plan a journey between two coordinate points using public transit.
    
    Args:
        origin_lat: Origin latitude (WGS84)
        origin_lon: Origin longitude (WGS84)
        dest_lat: Destination latitude (WGS84)
        dest_lon: Destination longitude (WGS84)
        departure_time: Desired departure time in ISO format (default: now)
        transport_modes: Preferred modes like ["metro", "bus"] (default: all)
    
    Returns:
        Formatted journey options with steps, times, and transfers
    """
    try:
        logger.info(f"Planning journey from ({origin_lat}, {origin_lon}) to ({dest_lat}, {dest_lon})")
        
        # Prepare parameters for journey planner API
        params = {
            "originLat": origin_lat,
            "originLon": origin_lon,
            "destLat": dest_lat,
            "destLon": dest_lon
        }
        
        if departure_time:
            params["departureTime"] = departure_time
        
        if transport_modes:
            api_modes = [TRANSPORT_MODES.get(mode, mode.upper()) for mode in transport_modes if TRANSPORT_MODES.get(mode)]
            if api_modes:
                params["transportModes"] = ",".join(api_modes)
        
        # Make API request
        data = await make_api_request("journey_planner", "journey", params)
        
        # Parse journey options
        journeys = []
        for journey_data in data.get("journeys", []):
            steps = []
            for step_data in journey_data.get("legs", []):
                step = JourneyStep(
                    transport_mode=step_data.get("mode", "").lower(),
                    line=step_data.get("line"),
                    origin=step_data.get("from", {}).get("name", ""),
                    destination=step_data.get("to", {}).get("name", ""),
                    departure_time=format_time(step_data.get("startTime", "")),
                    arrival_time=format_time(step_data.get("endTime", "")),
                    duration_minutes=step_data.get("duration", 0) // 60
                )
                steps.append(step)
            
            journey = Journey(
                total_duration_minutes=journey_data.get("duration", 0) // 60,
                departure_time=format_time(journey_data.get("startTime", "")),
                arrival_time=format_time(journey_data.get("endTime", "")),
                steps=steps,
                changes=journey_data.get("transfers", 0)
            )
            journeys.append(journey)
        
        # Format output
        result = f"Journey from ({origin_lat}, {origin_lon}) to ({dest_lat}, {dest_lon}):\n\n"
        
        if not journeys:
            return result + "No journey options found. Check coordinates and try again."
        
        for i, journey in enumerate(journeys, 1):
            result += f"Option {i}: {journey.total_duration_minutes} min, {journey.changes} changes\n"
            result += f"Depart: {journey.departure_time} → Arrive: {journey.arrival_time}\n"
            
            for j, step in enumerate(journey.steps):
                if step.transport_mode == "walk":
                    result += f"  {j+1}. Walk: {step.origin} → {step.destination} ({step.duration_minutes} min)\n"
                else:
                    result += f"  {j+1}. {step.transport_mode.title()} {step.line}: {step.origin} → {step.destination}\n"
                    result += f"      {step.departure_time} → {step.arrival_time} ({step.duration_minutes} min)\n"
            result += "\n"
        
        return result
        
    except Exception as e:
        logger.error(f"Failed to plan journey: {e}")
        return f"Error planning journey: {str(e)}"


@mcp.tool()
async def get_deviations(
    transport_modes: Optional[List[str]] = None,
    lines: Optional[List[str]] = None,
    severity: Optional[str] = None
) -> str:
    """
    Get current traffic disruptions and service alerts.
    
    Args:
        transport_modes: Filter by modes like ["metro", "bus"] (default: all)
        lines: Filter by specific lines like ["Red line", "Blue line"] (default: all)
        severity: Filter by severity like "high", "medium", "low" (default: all)
    
    Returns:
        Formatted list of current disruptions with details
    """
    try:
        logger.info("Getting current traffic deviations")
        
        params = {}
        if transport_modes:
            api_modes = [TRANSPORT_MODES.get(mode, mode.upper()) for mode in transport_modes if TRANSPORT_MODES.get(mode)]
            if api_modes:
                params["transportModes"] = ",".join(api_modes)
        
        if lines:
            params["lines"] = ",".join(lines)
        
        if severity:
            params["severity"] = severity
        
        data = await make_api_request("deviations", "deviations", params)
        
        deviations = []
        for dev_data in data.get("deviations", []):
            deviation = Deviation(
                title=dev_data.get("title", ""),
                description=dev_data.get("description", ""),
                severity=dev_data.get("severity", ""),
                affected_lines=dev_data.get("affectedLines", []),
                affected_stops=dev_data.get("affectedStops", []),
                valid_from=dev_data.get("validFrom"),
                valid_to=dev_data.get("validTo")
            )
            deviations.append(deviation)
        
        # Format output
        result = f"Current traffic disruptions ({len(deviations)} active):\n\n"
        
        if not deviations:
            return result + "✅ No current disruptions reported."
        
        for deviation in deviations:
            result += f"🚨 {deviation.title}\n"
            result += f"   Severity: {deviation.severity.title()}\n"
            result += f"   Description: {deviation.description}\n"
            
            if deviation.affected_lines:
                result += f"   Affected lines: {', '.join(deviation.affected_lines)}\n"
            
            if deviation.affected_stops:
                result += f"   Affected stops: {', '.join(deviation.affected_stops[:3])}"
                if len(deviation.affected_stops) > 3:
                    result += f" (+{len(deviation.affected_stops) - 3} more)"
                result += "\n"
            
            if deviation.valid_from:
                result += f"   Valid from: {format_time(deviation.valid_from)}\n"
            
            if deviation.valid_to:
                result += f"   Valid until: {format_time(deviation.valid_to)}\n"
            
            result += "\n"
        
        return result
        
    except Exception as e:
        logger.error(f"Failed to get deviations: {e}")
        return f"Error getting deviations: {str(e)}"


@mcp.tool()
async def check_saved_route(route_name: str) -> str:
    """
    Check status of a pre-configured route for quick monitoring.
    
    Args:
        route_name: Name of saved route (e.g., "home_to_work", "work_to_home")
    
    Returns:
        Route status summary with any issues and recommended departure time
    """
    try:
        logger.info(f"Checking saved route: {route_name}")
        
        if route_name not in SAVED_ROUTES:
            available_routes = ", ".join(SAVED_ROUTES.keys())
            return f"Route '{route_name}' not found. Available routes: {available_routes}"
        
        route = SAVED_ROUTES[route_name]
        origin = route["origin"]
        destination = route["destination"]
        
        # Get journey options
        journey_result = await plan_journey_by_coordinates(
            origin_lat=origin["lat"],
            origin_lon=origin["lon"],
            dest_lat=destination["lat"],
            dest_lon=destination["lon"]
        )
        
        # Get current deviations
        deviations_result = await get_deviations()
        
        # Calculate if there are delays
        typical_duration = route.get("typical_duration_minutes", 0)
        
        result = f"Route Status: {route['name']}\n"
        result += f"From: {origin['label']} ({origin['lat']}, {origin['lon']})\n"
        result += f"To: {destination['label']} ({destination['lat']}, {destination['lon']})\n\n"
        
        result += "Journey Options:\n"
        result += journey_result + "\n"
        
        result += "Current Disruptions:\n"
        result += deviations_result + "\n"
        
        if typical_duration > 0:
            result += f"Typical duration: {typical_duration} minutes\n"
            result += "⚠️ Compare with current journey times above for delays\n"
        
        return result
        
    except Exception as e:
        logger.error(f"Failed to check saved route: {e}")
        return f"Error checking saved route: {str(e)}"


if __name__ == "__main__":
    import asyncio
    asyncio.run(mcp.run())
