"""
Google Maps Platform Travel & Route Matrix Service.
Strictly uses modern Google Maps Routes API v2:
- https://routes.googleapis.com/directions/v2:computeRoutes
- https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix
Docs: https://developers.google.com/maps/documentation/routes?utm_campaign=gmp_git_agentskills_v1

Compliance (Google Maps Platform Terms of Service Section 3.2.3):
- Stores canonical `google_place_id` permanently in `locations`.
- Never bulk-scrapes or permanently caches route durations/distances.
- Explicitly sets `X-Goog-FieldMask` to minimize latency and SKU cost.
"""
from __future__ import annotations

from datetime import datetime
import math
import re
from typing import Dict, List, Optional, Tuple
import httpx

from engine.config import settings
from engine.models import Location, LocationType, TravelCheckResult, TravelMode

ROUTES_V2_ENDPOINT = "https://routes.googleapis.com/directions/v2:computeRoutes"
ROUTE_MATRIX_V2_ENDPOINT = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"

LAT_LNG_URL_REGEX = re.compile(r"@(-?\d+\.\d+),(-?\d+\.\d+)")
QUERY_COORDS_REGEX = re.compile(r"[?&]q=(-?\d+\.\d+),(-?\d+\.\d+)")


def parse_google_maps_link(url: str) -> Dict[str, Optional[str | float]]:
    """Validates a Google Maps URL and extracts coordinates if embedded in the URL."""
    cleaned = (url or "").strip()
    is_valid_domain = any(
        host in cleaned.lower()
        for host in ("maps.app.goo.gl", "goo.gl/maps", "google.com/maps", "maps.google.com")
    )
    if not is_valid_domain:
        return {"is_valid": False, "latitude": None, "longitude": None}

    match = LAT_LNG_URL_REGEX.search(cleaned) or QUERY_COORDS_REGEX.search(cleaned)
    if match:
        return {
            "is_valid": True,
            "latitude": float(match.group(1)),
            "longitude": float(match.group(2)),
        }
    return {"is_valid": True, "latitude": None, "longitude": None}


class TravelService:
    def __init__(
        self,
        api_key: Optional[str] = None,
        mock_mode: Optional[bool] = None,
        mock_duration_overrides: Optional[Dict[Tuple[str, str], int]] = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.google_maps_api_key
        self.mock_mode = mock_mode if mock_mode is not None else (settings.google_maps_mock_mode or not self.api_key)
        self.mock_duration_overrides = mock_duration_overrides or {}

    def check_transition_feasibility(
        self,
        origin: Location,
        destination: Location,
        available_gap_mins: int,
        travel_mode: TravelMode = TravelMode.TWO_WHEELER,
        departure_time: Optional[datetime] = None,
    ) -> TravelCheckResult:
        """
        Calculates whether a trainer can realistically move from `origin` to `destination`
        within `available_gap_mins`, accounting for online classes, same-society classes,
        traffic-aware travel time, and residential society security gate buffers.
        """
        # Case 1: Either class is Online -> no physical road travel between two physical student homes
        if origin.location_type == LocationType.ONLINE or destination.location_type == LocationType.ONLINE:
            setup_buffer = (
                0
                if origin.location_type == LocationType.ONLINE and destination.location_type == LocationType.ONLINE
                else settings.online_setup_buffer_mins
            )
            feasible = available_gap_mins >= setup_buffer
            return TravelCheckResult(
                from_location_id=origin.location_id,
                to_location_id=destination.location_id,
                road_duration_mins=0,
                gate_buffer_mins=setup_buffer,
                total_required_mins=setup_buffer,
                available_gap_mins=available_gap_mins,
                is_feasible=feasible,
                provider_source="ONLINE_ZERO_TRAVEL",
                explanation=(
                    f"Online session transition requires {setup_buffer}m setup buffer; "
                    f"{available_gap_mins}m gap available ({'Feasible' if feasible else 'Insufficient gap'})."
                ),
            )

        # Case 2: Consecutive classes in the exact same residential society / school
        if origin.location_id == destination.location_id:
            internal_walk_mins = 2
            feasible = available_gap_mins >= internal_walk_mins
            return TravelCheckResult(
                from_location_id=origin.location_id,
                to_location_id=destination.location_id,
                road_duration_mins=0,
                gate_buffer_mins=internal_walk_mins,
                total_required_mins=internal_walk_mins,
                available_gap_mins=available_gap_mins,
                is_feasible=feasible,
                provider_source="MANUAL_ADMIN_RULE",
                explanation=(
                    f"Same society/venue ({destination.location_name}): 0m road travel, "
                    f"{internal_walk_mins}m internal tower transition."
                ),
            )

        # Case 3: Physical travel between two distinct locations
        road_mins, source = self._fetch_road_duration_mins(origin, destination, travel_mode, departure_time)
        gate_buffer = destination.gate_buffer_mins
        total_required = road_mins + gate_buffer
        feasible = available_gap_mins >= total_required

        return TravelCheckResult(
            from_location_id=origin.location_id,
            to_location_id=destination.location_id,
            road_duration_mins=road_mins,
            gate_buffer_mins=gate_buffer,
            total_required_mins=total_required,
            available_gap_mins=available_gap_mins,
            is_feasible=feasible,
            provider_source=source,
            explanation=(
                f"{origin.location_name} -> {destination.location_name} ({travel_mode.value}): "
                f"{road_mins}m travel + {gate_buffer}m society gate/lift buffer = {total_required}m needed "
                f"vs {available_gap_mins}m gap ({'Feasible' if feasible else 'INFEASIBLE'})."
            ),
        )

    def _fetch_road_duration_mins(
        self,
        origin: Location,
        destination: Location,
        travel_mode: TravelMode,
        departure_time: Optional[datetime],
    ) -> Tuple[int, str]:
        pair_key = (origin.location_id, destination.location_id)
        reverse_key = (destination.location_id, origin.location_id)
        if pair_key in self.mock_duration_overrides:
            return self.mock_duration_overrides[pair_key], "MANUAL_ADMIN_RULE"
        if reverse_key in self.mock_duration_overrides:
            return self.mock_duration_overrides[reverse_key], "MANUAL_ADMIN_RULE"

        if self.mock_mode:
            return self._estimate_offline_haversine_mins(origin, destination, travel_mode), "MANUAL_ADMIN_RULE"

        payload: Dict[str, object] = {
            "origin": self._to_waypoint(origin),
            "destination": self._to_waypoint(destination),
            "travelMode": travel_mode.value,
        }
        if travel_mode in (TravelMode.DRIVE, TravelMode.TWO_WHEELER):
            payload["routingPreference"] = "TRAFFIC_AWARE"
            if departure_time and departure_time > datetime.now(departure_time.tzinfo):
                payload["departureTime"] = departure_time.isoformat()

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "routes.duration,routes.distanceMeters",
        }
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(ROUTES_V2_ENDPOINT, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        routes = data.get("routes", [])
        if not routes:
            raise ValueError(f"Google Maps Routes API returned no route between {origin.location_id} and {destination.location_id}")

        duration_str: str = routes[0].get("duration", "0s")  # e.g., "1485s"
        seconds = int(duration_str.rstrip("s"))
        return math.ceil(seconds / 60.0), "GOOGLE_ROUTES_API_LIVE"

    def compute_route_matrix_live(
        self,
        origins: List[Location],
        destinations: List[Location],
        travel_mode: TravelMode = TravelMode.TWO_WHEELER,
    ) -> List[Dict[str, object]]:
        """
        Batch evaluates M x N origin-destination pairs in a single HTTP request using
        Routes API v2 `computeRouteMatrix` (used when ranking multiple replacement trainers).
        """
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "originIndex,destinationIndex,status,condition,distanceMeters,duration",
        }
        body: Dict[str, object] = {
            "origins": [{"waypoint": self._to_waypoint(loc)} for loc in origins],
            "destinations": [{"waypoint": self._to_waypoint(loc)} for loc in destinations],
            "travelMode": travel_mode.value,
        }
        if travel_mode in (TravelMode.DRIVE, TravelMode.TWO_WHEELER):
            body["routingPreference"] = "TRAFFIC_AWARE"

        with httpx.Client(timeout=12.0) as client:
            resp = client.post(ROUTE_MATRIX_V2_ENDPOINT, json=body, headers=headers)
            resp.raise_for_status()
            return resp.json()

    @staticmethod
    def _to_waypoint(loc: Location) -> Dict[str, object]:
        if loc.google_place_id:
            return {"placeId": loc.google_place_id}
        if loc.latitude is not None and loc.longitude is not None:
            return {"location": {"latLng": {"latitude": loc.latitude, "longitude": loc.longitude}}}
        return {"address": loc.location_name}

    @staticmethod
    def _estimate_offline_haversine_mins(origin: Location, destination: Location, mode: TravelMode) -> int:
        if (
            origin.latitude is not None
            and origin.longitude is not None
            and destination.latitude is not None
            and destination.longitude is not None
        ):
            r_km = 6371.0
            d_lat = math.radians(destination.latitude - origin.latitude)
            d_lon = math.radians(destination.longitude - origin.longitude)
            a = (
                math.sin(d_lat / 2) ** 2
                + math.cos(math.radians(origin.latitude))
                * math.cos(math.radians(destination.latitude))
                * math.sin(d_lon / 2) ** 2
            )
            dist_km = 2 * r_km * math.asin(math.sqrt(a)) * 1.35  # 1.35 urban road winding factor
            speed_kmh = 24.0 if mode == TravelMode.TWO_WHEELER else 20.0
            return max(5, math.ceil((dist_km / speed_kmh) * 60.0))
        return 20
