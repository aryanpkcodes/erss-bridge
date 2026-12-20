"""Build pseudo-anonymized readiness and highway incident payloads."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import Any


def create_incident_id(lat: float, lon: float, acuity: str) -> str:
    """Create a session-safe identifier without exposing coordinates."""
    salt = secrets.token_bytes(16)
    digest = hashlib.sha256(
        f"{lat:.5f}|{lon:.5f}|{acuity}|".encode() + salt
    ).hexdigest()[:12].upper()
    return f"ERS-{digest}"


def build_readiness_packet(
    *,
    lat: float,
    lon: float,
    acuity: str,
    reasons: list[str],
    transfer_type: str,
    eta_minutes: float | None,
    destination_name: str | None,
    stabilization_name: str | None = None,
    incident_id: str | None = None,
    mechanism: str | None = None,
    readiness_checklist: list[str] | None = None,
) -> dict[str, Any]:
    eta = None if eta_minutes is None else round(eta_minutes)
    case_id = incident_id or create_incident_id(lat, lon, acuity)

    return {
        "resourceType": "Bundle",
        "profile": "ERSS-Bridge/PreArrivalReadiness-v0.1",
        "identifier": case_id,
        "incidentId": case_id,
        "case_id": case_id,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "privacy": {
            "piiIncluded": False,
            "note": "No patient name, phone, or exact patient identifier included.",
        },
        "incident": {
            "approximateLocation": {
                "latitude": round(lat, 3),
                "longitude": round(lon, 3),
            },
            "acuity": acuity,
            "xAbcdeFlags": reasons,
            "mechanismOfInjury": mechanism,
        },
        "transport": {
            "transferType": transfer_type,
            "etaWindowMinutes": (
                None
                if eta is None
                else {"earliest": max(0, eta - 5), "latest": eta + 5}
            ),
            "initialDestination": (
                stabilization_name
                if transfer_type == "SECONDARY_STABILIZATION"
                else destination_name
            ),
            "definitiveDestination": destination_name,
        },
        "suggestedReadinessChecklist": readiness_checklist
        or ["Standard outpatient / minor-injury bay (no full trauma activation)"],
        "simulationNotice": (
            "Readiness payload is a prototype; it is not transmitted to a hospital."
        ),
    }


def build_1033_alert(
    *,
    lat: float,
    lon: float,
    road_name: str | None,
    acuity: str,
    incident_id: str | None = None,
) -> dict[str, Any]:
    case_id = incident_id or create_incident_id(lat, lon, acuity)
    return {
        "schema": "ERSS-Bridge/NHAI1033-Incident-v0.1",
        "incidentId": case_id,
        "case_id": case_id,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": "CRASH_SCENE_CLEARANCE_REQUEST",
        "priority": "URGENT" if acuity == "RED" else "ROUTINE",
        "carriagewayPoint": {
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "snapStatus": "OSM_NEAREST_ROAD_NODE",
        },
        "roadName": road_name or "Unknown road",
        "requestedActions": [
            "Alert highway patrol",
            "Assess lane blockage",
            "Coordinate safe scene/tow clearance",
        ],
        "simulationNotice": "Payload is displayed locally only; no 1033 dispatch is sent.",
    }


def to_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)