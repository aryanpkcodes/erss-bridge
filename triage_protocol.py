"""Deterministic, simulation-only X-ABCDE triage and destination logic."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class TriageResult:
    acuity: str
    reasons: tuple[str, ...]
    transfer_type: str
    stabilization_required: bool
    threshold_minutes: float
    threshold_km: float

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["reasons"] = list(self.reasons)
        return data


def classify_xabcde(
    *,
    uncontrolled_bleeding: bool,
    airway_breathing_compromise: bool,
    shock_low_bp: bool,
    avpu_not_alert: bool,
    suspected_fracture_moderate_injury: bool = False,
) -> tuple[str, tuple[str, ...]]:
    """RED for an immediate threat, YELLOW for alert moderate injury, else GREEN."""
    flags = {
        "X: uncontrolled bleeding": uncontrolled_bleeding,
        "A/B: airway or breathing compromise": airway_breathing_compromise,
        "C: shock or low blood pressure": shock_low_bp,
        "D: AVPU below Alert": avpu_not_alert,
    }
    reasons = tuple(label for label, active in flags.items() if active)
    yellow_reason = "YELLOW: suspected fracture / moderate injury / severe pain, alert"

    if reasons:
        if suspected_fracture_moderate_injury:
            reasons += (yellow_reason,)
        return "RED", reasons
    if suspected_fracture_moderate_injury:
        return "YELLOW", (yellow_reason,)
    return "GREEN", ("No flags selected",)


def readiness_checklist(
    acuity: str,
    reasons: tuple[str, ...] | list[str],
) -> list[str]:
    """Return specific receiving-ER actions for each active triage flag."""
    actions = []
    active = " ".join(reasons)

    if "X: " in active:
        actions.append(
            "Massive transfusion / O-negative blood & hemorrhage-control/tourniquet bay"
        )
    if "A/B: " in active:
        actions.append("Intubation tray, ventilator, chest-tube kit & airway lead")
    if "C: " in active:
        actions.append(
            "Dual wide-bore IV access, warm crystalloids, vasopressors & FAST ultrasound"
        )
    if "D: " in active:
        actions.append("CT Head suite standby, neurosurgery alert & cervical spine collar")
    if "YELLOW:" in active or acuity.upper() == "YELLOW":
        actions.append("X-ray / ortho bay & standard analgesia setup")
    if acuity.upper() == "GREEN" or not actions:
        actions.append("Standard outpatient / minor-injury bay (no full trauma activation)")

    return actions


def destination_decision(
    acuity: str,
    tertiary_minutes: float | None,
    tertiary_km: float | None,
    *,
    threshold_minutes: float = 30,
    threshold_km: float = 50,
) -> TriageResult:
    """Apply the configurable two-stage threshold to RED cases."""
    exceeds = (
        (tertiary_minutes is not None and tertiary_minutes > threshold_minutes)
        or (tertiary_km is not None and tertiary_km > threshold_km)
    )
    stabilize = acuity.upper() == "RED" and exceeds
    return TriageResult(
        acuity=acuity.upper(),
        reasons=(),
        transfer_type="SECONDARY_STABILIZATION" if stabilize else "DIRECT",
        stabilization_required=stabilize,
        threshold_minutes=float(threshold_minutes),
        threshold_km=float(threshold_km),
    )