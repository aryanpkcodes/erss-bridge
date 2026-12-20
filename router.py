"""Zero-key OSM geocoding, OSRM routing, and resilient hospital lookup."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import requests
import streamlit as st
from geopy.extra.rate_limiter import RateLimiter
from geopy.geocoders import Nominatim

DEFAULT_RADIUS_M = 8_000
MAX_RADIUS_M = 15_000
OSRM_BASE = "https://router.project-osrm.org/route/v1/driving"
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
)
PHOTON_ENDPOINT = "https://photon.komoot.io/api/"
OVERPASS_TIMEOUT_SECONDS = 8
PHOTON_MAX_DISTANCE_KM = 60

SPECIALTY_EXCLUDE = (
    "urology", "eye", "dental", "maternity", "women", "fertility", "ivf",
    "skin", "derma", "ent", "dialysis", "ayurveda", "homeo", "psychiatr",
    "rehab", "cosmetic",
)
ROAD_NAME_RE = re.compile(r"\b(road|lane|street|marg|avenue|cross)\b", re.IGNORECASE)
SPECIALTY_RE = re.compile(
    r"\b("
    + "|".join(
        re.escape(term)
        for term in SPECIALTY_EXCLUDE
        if term not in {"homeo", "psychiatr"}
    )
    + r"|homeo\w*|psychiatr\w*)\b",
    re.IGNORECASE,
)


def _has_healthcare_tag(tags: dict[str, Any]) -> bool:
    return (
        str(tags.get("amenity", "")).lower() in {"hospital", "clinic", "doctors"}
        or str(tags.get("healthcare", "")).lower() in {"hospital", "clinic", "doctor"}
        or (
            str(tags.get("osm_key", "")).lower() in {"amenity", "healthcare"}
            and str(tags.get("osm_value", "")).lower()
            in {"hospital", "clinic", "doctor", "doctors"}
        )
    )


def _is_rejected_road_name(facility: dict[str, Any]) -> bool:
    name = str(facility.get("name", ""))
    if not ROAD_NAME_RE.search(name):
        return False
    tags = facility.get("tags", {})
    allowed_name = any(term in name.lower() for term in ("hospital", "medical", "clinic"))
    return not (allowed_name and _has_healthcare_tag(tags))


def _annotate_polytrauma_fit(facility: dict[str, Any]) -> dict[str, Any]:
    item = dict(facility)
    searchable = " ".join(
        (
            str(item.get("name", "")),
            json.dumps(item.get("tags", {}), ensure_ascii=False),
        )
    ).lower()
    matches = list(
        dict.fromkeys(match.group(0).lower() for match in SPECIALTY_RE.finditer(searchable))
    )
    item["polytrauma_excluded"] = bool(matches)
    if matches:
        item["polytrauma_exclusion_reason"] = (
            "Specialty facility excluded for polytrauma: " + ", ".join(matches)
        )
    return item


def geocode_location(query: str) -> tuple[float, float]:
    text = query.strip()
    if not text:
        raise ValueError("Enter a place or latitude, longitude.")
    try:
        parts = [float(part.strip()) for part in text.split(",")]
        if len(parts) == 2 and -90 <= parts[0] <= 90 and -180 <= parts[1] <= 180:
            return parts[0], parts[1]
    except ValueError:
        pass
    geolocator = Nominatim(user_agent="ERSS-Bridge-hackathon/1.0", timeout=10)
    result = RateLimiter(geolocator.geocode, min_delay_seconds=1)(text + ", India")
    if result is None:
        raise ValueError("Location not found. Try a more specific Indian place or enter lat, lon.")
    return float(result.latitude), float(result.longitude)


def _json_hospitals(source: str | None) -> list[dict[str, Any]]:
    if not source:
        return []
    candidate = Path(source)
    raw = candidate.read_text(encoding="utf-8") if candidate.exists() else source
    data = json.loads(raw)
    if isinstance(data, dict):
        data = data.get("hospitals", [])
    if not isinstance(data, list):
        raise ValueError("hospitals.json must be a list or an object with a 'hospitals' list.")

    result = []
    for index, item in enumerate(data):
        lat = item.get("lat", item.get("latitude"))
        lon = item.get("lon", item.get("longitude"))
        if lat is None or lon is None:
            continue
        result.append(
            {
                "name": str(item.get("name", f"Custom facility {index + 1}")),
                "lat": float(lat),
                "lon": float(lon),
                "kind": str(item.get("kind", item.get("type", "hospital"))).lower(),
                "tags": item,
                "source": "custom override",
            }
        )
    return result


def _prefer_named_and_label_unnamed(
    facilities: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Prefer named facilities and assign useful labels to remaining entries."""
    facilities = [
        facility for facility in facilities if not _is_rejected_road_name(facility)
    ]
    named = [
        facility
        for facility in facilities
        if str(facility.get("tags", {}).get("name", "")).strip()
    ]
    selected = named if len(named) >= 2 else facilities

    normalized = []
    for facility in selected:
        item = dict(facility)
        tags = item.get("tags", {})
        if not str(tags.get("name", "")).strip():
            item["name"] = (
                tags.get("operator")
                or tags.get("addr:street")
                or f"Unnamed Hospital ({item['lat']:.4f}, {item['lon']:.4f})"
            )
        normalized.append(_annotate_polytrauma_fit(item))
    return normalized


@st.cache_data(show_spinner=False, ttl=21_600)
def _overpass_hospitals(lat: float, lon: float, radius_m: int) -> list[dict[str, Any]]:
    radius = max(1_000, int(radius_m))
    clauses = []
    for element in ("node", "way", "relation"):
        for key, value in (
            ("amenity", "hospital"),
            ("healthcare", "hospital"),
            ("amenity", "clinic"),
        ):
            clauses.append(
                f'{element}(around:{radius},{lat},{lon})[{key}="{value}"];'
            )
    query = (
        f"[out:json][timeout:{OVERPASS_TIMEOUT_SECONDS}];"
        f"({''.join(clauses)});out center;"
    )
    headers = {"User-Agent": "ERSS-Bridge/1.0 (hackathon demonstration)"}
    last_error: Exception | None = None
    completed_request = False

    for endpoint in OVERPASS_ENDPOINTS:
        try:
            response = requests.post(
                endpoint,
                data={"data": query},
                headers=headers,
                timeout=OVERPASS_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            completed_request = True
            payload = response.json()
            facilities = []
            for item in payload.get("elements", []):
                tags = item.get("tags", {})
                center = item.get("center", {})
                item_lat = item.get("lat", center.get("lat"))
                item_lon = item.get("lon", center.get("lon"))
                if item_lat is None or item_lon is None:
                    continue
                facilities.append(
                    {
                        "name": tags.get("name", ""),
                        "lat": float(item_lat),
                        "lon": float(item_lon),
                        "kind": tags.get(
                            "healthcare", tags.get("amenity", "hospital")
                        ),
                        "tags": tags,
                        "source": "OpenStreetMap / Overpass",
                    }
                )
            if facilities:
                return _prefer_named_and_label_unnamed(facilities)
        except Exception as exc:
            last_error = exc

    if last_error and not completed_request:
        raise RuntimeError(
            f"Overpass endpoints unavailable: {type(last_error).__name__}"
        ) from last_error
    return []


def _photon_hospitals(lat: float, lon: float) -> list[dict[str, Any]]:
    response = requests.get(
        PHOTON_ENDPOINT,
        params={"q": "hospital", "lat": lat, "lon": lon, "limit": 12},
        headers={"User-Agent": "ERSS-Bridge/1.0 (hackathon demonstration)"},
        timeout=8,
    )
    response.raise_for_status()

    results = []
    for feature in response.json().get("features", []):
        coordinates = feature.get("geometry", {}).get("coordinates", [])
        if len(coordinates) < 2:
            continue
        item_lon, item_lat = float(coordinates[0]), float(coordinates[1])
        distance = _haversine_km(lat, lon, item_lat, item_lon)
        if distance > PHOTON_MAX_DISTANCE_KM:
            continue

        properties = feature.get("properties", {})
        results.append(
            {
                "name": str(properties.get("name") or ""),
                "lat": item_lat,
                "lon": item_lon,
                "kind": str(properties.get("osm_value", "hospital")),
                "tags": properties,
                "source": "Photon / OpenStreetMap",
                "straight_line_km": distance,
            }
        )
    return _prefer_named_and_label_unnamed(results)


def fetch_hospitals(
    lat: float,
    lon: float,
    radius_m: int = DEFAULT_RADIUS_M,
    custom_json: str | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Find nearby OSM facilities, expanding the radius and using Photon as fallback."""
    custom = _json_hospitals(custom_json)
    if custom:
        return custom, f"Using {len(custom)} custom facility records."

    requested_radius = max(1_000, int(radius_m))
    search_radii = list(dict.fromkeys((requested_radius, 25_000, 45_000)))
    overpass_errors = []

    for radius in search_radii:
        try:
            live = _overpass_hospitals(round(lat, 5), round(lon, 5), radius)
            if live:
                return live, (
                    f"Loaded {len(live)} live OSM facilities "
                    f"within {radius / 1000:.0f} km."
                )
        except Exception as exc:
            overpass_errors.append(
                f"{type(exc).__name__} at {radius / 1000:.0f} km"
            )
            break

    try:
        photon = _photon_hospitals(float(lat), float(lon))
        if photon:
            return photon, (
                f"Overpass returned no usable facilities; loaded {len(photon)} "
                f"Photon OSM results within {PHOTON_MAX_DISTANCE_KM} km."
            )
    except Exception as exc:
        overpass_errors.append(f"Photon {type(exc).__name__}")

    detail = "; ".join(overpass_errors) if overpass_errors else "no facilities returned"
    return [], (
        "No hospitals or clinics were returned within 60 km of this coordinate. "
        "Upload a custom hospitals.json to continue. "
        f"Lookup details: {detail}."
    )


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_km = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    )
    return 2 * earth_km * math.asin(math.sqrt(a))


@st.cache_data(show_spinner=False, ttl=3_600)
def _osrm_route(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
) -> dict[str, Any]:
    """Return OSRM's OSM road route and original GeoJSON geometry."""
    url = (
        f"{OSRM_BASE}/{origin_lon},{origin_lat};{dest_lon},{dest_lat}"
        "?overview=full&geometries=geojson&steps=true"
    )
    response = requests.get(
        url, headers={"User-Agent": "ERSS-Bridge/1.0"}, timeout=10
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise RuntimeError(payload.get("message", "OSRM found no drivable route."))

    route = payload["routes"][0]
    road_names = []
    for leg in route.get("legs", []):
        for step in leg.get("steps", []):
            name = step.get("name")
            if name and name not in road_names:
                road_names.append(name)

    geojson = route["geometry"]
    coords_lonlat = geojson.get("coordinates", [])
    return {
        "minutes": float(route["duration"]) / 60.0,
        "km": float(route["distance"]) / 1000.0,
        "route": [[float(lat), float(lon)] for lon, lat in coords_lonlat],
        "geojson": geojson,
        "road_name": ", ".join(road_names[:3]) or "Unnamed OSM road",
        "nodes": len(coords_lonlat),
        "routing_source": "OSRM / OpenStreetMap",
    }


def route_to_facilities(
    crash_lat: float,
    crash_lon: float,
    facilities: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Route to nearby facility candidates over OSRM; isolate failures per candidate."""
    facilities = [
        _annotate_polytrauma_fit(facility)
        for facility in facilities
        if not _is_rejected_road_name(facility)
    ]
    candidates = sorted(
        facilities,
        key=lambda facility: _haversine_km(
            crash_lat, crash_lon, facility["lat"], facility["lon"]
        ),
    )[:12]

    choices = []
    for facility in candidates:
        try:
            metrics = _osrm_route(
                float(crash_lat),
                float(crash_lon),
                float(facility["lat"]),
                float(facility["lon"]),
            )
            choices.append({**facility, **metrics})
        except Exception as exc:
            choices.append(
                {
                    **facility,
                    "minutes": None,
                    "km": None,
                    "route": [],
                    "geojson": None,
                    "road_name": "Route unavailable",
                    "routing_source": "OSRM unavailable",
                    "route_error": f"{type(exc).__name__}: {exc}",
                }
            )
    return sorted(
        choices,
        key=lambda item: (
            item["minutes"] if item["minutes"] is not None else math.inf
        ),
    )


def classify_facility(facility: dict[str, Any]) -> str:
    """Use candidate tags; designations are not verified."""
    if facility.get("capability"):
        return str(facility["capability"])
    text = " ".join(
        str(facility.get(key, "")) for key in ("name", "kind", "tags")
    ).lower()
    if any(
        term in text
        for term in (
            "medical college", "tertiary", "trauma centre",
            "trauma center", "super specialty",
        )
    ):
        return "TERTIARY / LEVEL-1 CANDIDATE"
    if any(
        term in text
        for term in (
            "community health", "chc", "district hospital",
            "primary health", "phc", "clinic",
        )
    ):
        return "STABILIZATION CANDIDATE"
    return "HOSPITAL (CAPABILITY UNVERIFIED)"