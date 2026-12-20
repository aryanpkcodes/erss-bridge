"""ERSS-Bridge operational prototype for dispatcher, EMT, and receiving ER roles."""
from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

import folium
import streamlit as st
from folium.plugins import AntPath
from streamlit_folium import st_folium

from handoff import (
    build_1033_alert,
    build_readiness_packet,
    create_incident_id,
    to_json,
)
from router import classify_facility, fetch_hospitals, geocode_location, route_to_facilities
from triage_protocol import classify_xabcde, destination_decision, readiness_checklist

st.set_page_config(page_title="ERSS-Bridge | CoERS 2027", page_icon="🚑", layout="wide")
st.markdown(
    """
<style>
:root { color-scheme: light; }
.stApp { background:#F3F5F8; color:#1F2937; }
[data-testid="stHeader"] { background:transparent; }
.block-container { padding-top:1.2rem; max-width:1500px; }
#MainMenu, footer, .stDeployButton { visibility:hidden; }
.masthead { margin:-1.2rem -2rem 1rem; padding:1.05rem 2rem .9rem; color:white;
  background:linear-gradient(to right,#FF9933 0 33.33%,#FFFFFF 33.33% 66.66%,#138808 66.66% 100%) top/100% 3px no-repeat,#1B365D; }
.masthead-row { display:flex; align-items:center; justify-content:space-between; gap:1rem; }
.masthead-title { color:white; font-size:1.65rem; font-weight:800; margin:0; }
.masthead-subtitle { color:#E8EDF5; font-size:.92rem; margin:.15rem 0 0; }
.masthead-pill { white-space:nowrap; border:1px solid #91A4C1; border-radius:999px; padding:.35rem .7rem;
  color:white; background:#27466F; font-size:.78rem; font-weight:700; }
.notice { border-left:4px solid #B45309; background:#FFFBEB; font-size:.82rem; padding:.65rem .85rem;
  margin:.25rem 0 1rem; border-top:1px solid #F2D6A2; border-right:1px solid #F2D6A2; border-bottom:1px solid #F2D6A2; }
.section-title { color:#1B365D; font-weight:750; font-size:1rem; padding:.45rem 0; margin:.4rem 0; border-bottom:1px solid #D0D7DE; }
.section-card { background:#FFFFFF; border:1px solid #D0D7DE; border-radius:4px; padding:14px 18px; margin:.4rem 0; }
[data-testid="stSidebar"] { background:#FFFFFF; border-right:1px solid #CBD2DC; }
[data-testid="stSidebar"] > div { border-right:1px solid #CBD2DC; }
div[data-testid="stHorizontalBlock"] [data-testid="stMetric"] { background:#FFFFFF; border:1px solid #D0D7DE;
  border-left:4px solid #1B365D; border-radius:4px; padding:12px 14px; min-height:94px; }
div[data-testid="stHorizontalBlock"] > div:nth-child(1) [data-testid="stMetric"] { border-left-color:#C8102E; }
div[data-testid="stHorizontalBlock"] > div:nth-child(2) [data-testid="stMetric"] { border-left-color:#1B365D; }
div[data-testid="stHorizontalBlock"] > div:nth-child(3) [data-testid="stMetric"] { border-left-color:#008C95; }
div[data-testid="stHorizontalBlock"] > div:nth-child(4) [data-testid="stMetric"] { border-left-color:#1B365D; }
[data-baseweb="tab-list"] { gap:.25rem; background:#E5E9F0; border-radius:4px; padding:.25rem; }
[data-baseweb="tab"] { background:#E5E9F0; color:#344054; border-radius:3px; padding:.55rem 1rem; }
[data-baseweb="tab"][aria-selected="true"] { background:#1B365D; color:#FFFFFF; }
[data-baseweb="tab-highlight"] { background:#1B365D; }
.route-legend { display:flex; gap:1.2rem; color:#344054; font-size:.82rem; margin:.45rem 0 .7rem; }
.legend-item { display:flex; align-items:center; gap:.4rem; }
.legend-line { width:26px; border-top:4px solid #1B365D; }
.legend-line.teal { border-top:4px dashed #008C95; }
.badge { display:inline-block; padding:.25rem .55rem; border-radius:3px; color:white; font-weight:700; font-size:.78rem; }
.badge-red { background:#C8102E; } .badge-yellow { background:#D97706; }
.badge-green { background:#15803D; } .badge-navy { background:#1B365D; }
.mono { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }
div.stButton > button[kind="primary"] { background:#1B365D; border-color:#1B365D; }
</style>
<header class="masthead"><div class="masthead-row"><div>
  <h1 class="masthead-title">ERSS-Bridge</h1>
  <p class="masthead-subtitle">Emergency Response Support System 112 — Pre-Arrival Trauma Handoff</p>
</div><span class="masthead-pill">CoERS 2027 · Theme 03 · PoC</span></div></header>
<div class="notice"><b>Proof of concept only — not for live clinical dispatch.</b>
 MoHFW means Ministry of Health &amp; Family Welfare. NHAI 1033 means National Highways Authority of India 1033 Patrol &amp; Tow.
 Clinical rules and facility capability labels are simulation aids; OSM/OSRM data does not confirm trauma capability, capacity, or acceptance.</div>
""",
    unsafe_allow_html=True,
)

for key, value in {
    "location_text": "13.0050, 74.8020",
    "map_click": None,
    "result": None,
    "case_id": None,
    "confirmed_handoff": None,
    "alert_status": "IDLE",
    "timeline": [],
    "sent_at": None,
    "response_at": None,
    "reroute_message": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = value
for key, value in {
    "bleeding": True,
    "airway": False,
    "shock": False,
    "avpu": False,
    "yellow": False,
}.items():
    st.session_state.setdefault(f"triage_{key}", value)
st.session_state.setdefault("mechanism", "Motor vehicle collision")


def _timestamp() -> str:
    return datetime.now().astimezone().strftime("%H:%M:%S %Z")


def _record_timeline(event: str, detail: str = "") -> str:
    stamp = _timestamp()
    st.session_state.timeline.append(
        {"event": event, "detail": detail, "time": stamp}
    )
    return stamp


def _same_facility(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (
        left.get("name") == right.get("name")
        and abs(float(left.get("lat", 0)) - float(right.get("lat", 0))) < 0.0001
        and abs(float(left.get("lon", 0)) - float(right.get("lon", 0))) < 0.0001
    )


def _feedback_banner() -> None:
    result = st.session_state.result
    if not result or not st.session_state.case_id:
        return

    hospital = (result.get("tertiary") or {}).get("name", "No assigned hospital")
    safe_case = escape(str(st.session_state.case_id))
    safe_hospital = escape(str(hospital))

    if st.session_state.alert_status == "ACCEPTED":
        st.success(
            f"ER Desk ACCEPTED Case {st.session_state.case_id} — "
            f"{hospital} · Ready for Arrival."
        )
    elif st.session_state.alert_status == "DIVERTED":
        if st.session_state.reroute_message:
            st.warning(st.session_state.reroute_message)
        else:
            st.warning(
                f"DIVERTED by {hospital} — No eligible alternate hospital was "
                f"returned for Case {st.session_state.case_id}."
            )
    elif st.session_state.alert_status == "SENT":
        st.info(f"EMT Alert Sent · Case {safe_case} · {safe_hospital}")


with st.sidebar:
    st.markdown(
        '<div class="section-title">Dispatch inputs</div>',
        unsafe_allow_html=True,
    )
    st.caption(
        "Presets populate inputs; all routing uses live OSRM and OpenStreetMap facility data."
    )
    if st.button("Sample 1 · Remote NH-66", use_container_width=True):
        st.session_state.location_text = "13.0050, 74.8020"
        st.session_state.map_click = None
        st.session_state.result = None
        st.session_state.case_id = create_incident_id(13.005, 74.802, "CASE")
        st.session_state.confirmed_handoff = None
        st.session_state.alert_status = "IDLE"
        st.session_state.timeline = []
        st.session_state.sent_at = None
        st.session_state.response_at = None
        st.session_state.reroute_message = None
        st.rerun()
    if st.button("Sample 2 · Bengaluru", use_container_width=True):
        st.session_state.location_text = "12.9756, 77.6068"
        st.session_state.map_click = None
        st.session_state.result = None
        st.session_state.case_id = create_incident_id(12.9756, 77.6068, "CASE")
        st.session_state.confirmed_handoff = None
        st.session_state.alert_status = "IDLE"
        st.session_state.timeline = []
        st.session_state.sent_at = None
        st.session_state.response_at = None
        st.session_state.reroute_message = None
        st.rerun()

    st.text_input("Crash location or latitude, longitude", key="location_text")
    threshold_minutes = st.slider("Two-stage threshold · minutes", 10, 90, 30, 5)
    threshold_km = st.slider("Two-stage threshold · kilometres", 10, 100, 50, 5)
    radius_km = st.slider("Initial facility search radius · km", 5, 15, 8, 1)
    with st.expander("Advanced: Override facility data", expanded=False):
        uploaded = st.file_uploader("Optional hospitals.json", type=["json"])
        pasted_json = st.text_area("Or paste facility JSON", height=90)
    custom_json = (
        uploaded.getvalue().decode("utf-8")
        if uploaded
        else pasted_json.strip() or None
    )

dispatcher_tab, emt_tab, er_tab = st.tabs(
    ["112 Dispatcher Console", "EMT Field Tablet", "Receiving ER Desk"]
)

with emt_tab:
    st.markdown(
        '<div class="section-title">Five-tap field triage</div>',
        unsafe_allow_html=True,
    )
    cols = st.columns(5)
    triage_locked = st.session_state.alert_status != "IDLE"
    cols[0].toggle(
        "X · Uncontrolled bleeding",
        key="triage_bleeding",
        disabled=triage_locked,
    )
    cols[1].toggle(
        "A/B · Airway or breathing compromise",
        key="triage_airway",
        disabled=triage_locked,
    )
    cols[2].toggle(
        "C · Shock / low blood pressure",
        key="triage_shock",
        disabled=triage_locked,
    )
    cols[3].toggle(
        "D · AVPU below Alert / unresponsive",
        key="triage_avpu",
        disabled=triage_locked,
    )
    cols[4].toggle(
        "YELLOW · Fracture / moderate injury / severe pain, alert",
        key="triage_yellow",
        disabled=triage_locked,
    )
    st.selectbox(
        "Mechanism of Injury",
        [
            "Motor vehicle collision",
            "Motorcycle crash",
            "Pedestrian struck",
            "Fall",
            "Other / unknown",
        ],
        key="mechanism",
        disabled=triage_locked,
    )
    acuity, reasons = classify_xabcde(
        uncontrolled_bleeding=st.session_state.triage_bleeding,
        airway_breathing_compromise=st.session_state.triage_airway,
        shock_low_bp=st.session_state.triage_shock,
        avpu_not_alert=st.session_state.triage_avpu,
        suspected_fracture_moderate_injury=st.session_state.triage_yellow,
    )
    triage_actions = readiness_checklist(acuity, reasons)
    severity_class = {
        "RED": "badge-red",
        "YELLOW": "badge-yellow",
        "GREEN": "badge-green",
    }[acuity]
    st.markdown(
        f'<div class="section-card"><span class="badge {severity_class}">{acuity}</span> '
        f'<b> Field assessment</b><br>{"; ".join(reasons)}</div>',
        unsafe_allow_html=True,
    )

    if st.button(
        "Confirm & Send Pre-Arrival Alert",
        type="primary",
        use_container_width=True,
        disabled=(
            st.session_state.result is None
            or st.session_state.alert_status != "IDLE"
        ),
    ):
        st.session_state.confirmed_handoff = {
            "incident_id": st.session_state.case_id,
            "acuity": acuity,
            "reasons": list(reasons),
            "mechanism": st.session_state.mechanism,
            "checklist": triage_actions,
        }
        st.session_state.alert_status = "SENT"
        st.session_state.sent_at = _record_timeline(
            "EMT Alert Sent",
            (st.session_state.result.get("tertiary") or {}).get(
                "name", "No assigned hospital"
            ),
        )

        active_result = st.session_state.result
        active_result["acuity"] = acuity
        active_result["reasons"] = list(reasons)
        active_result["mechanism"] = st.session_state.mechanism
        active_result["packet"] = build_readiness_packet(
            lat=active_result["crash"][0],
            lon=active_result["crash"][1],
            acuity=acuity,
            reasons=list(reasons),
            transfer_type=active_result["decision"]["transfer_type"],
            eta_minutes=(
                active_result["tertiary"]["minutes"]
                if active_result["tertiary"]
                else None
            ),
            destination_name=(
                active_result["tertiary"]["name"]
                if active_result["tertiary"]
                else None
            ),
            stabilization_name=(
                active_result["stabilization"]["name"]
                if active_result["stabilization"]
                else None
            ),
            incident_id=st.session_state.case_id,
            mechanism=st.session_state.mechanism,
            readiness_checklist=triage_actions,
        )
        active_result["alert"] = build_1033_alert(
            lat=active_result["crash"][0],
            lon=active_result["crash"][1],
            road_name=(active_result["tertiary"] or {}).get("road_name"),
            acuity=acuity,
            incident_id=st.session_state.case_id,
        )
        st.toast("Field assessment confirmed. Receiving ER desk status updated.")

    if st.session_state.alert_status == "IDLE":
        st.caption("Confirm the field assessment to update the Receiving ER Desk tab.")
    _feedback_banner()


with dispatcher_tab:
    current_result = st.session_state.result
    if current_result:
        map_center = current_result["crash"]
    elif st.session_state.map_click:
        map_center = st.session_state.map_click
    else:
        try:
            coordinate_parts = [
                float(part.strip())
                for part in st.session_state.location_text.split(",")
            ]
            map_center = (
                tuple(coordinate_parts)
                if len(coordinate_parts) == 2
                else (12.9756, 77.6068)
            )
        except (TypeError, ValueError):
            map_center = (12.9756, 77.6068)

    st.markdown(
        '<div class="section-title">Incident map</div>',
        unsafe_allow_html=True,
    )
    map_col, map_action = st.columns([4, 1])
    with map_col:
        st.caption(
            "Click the map to set the crash point. Routes follow directed OSM road geometry via OSRM."
        )
    with map_action:
        run_routing = st.button(
            "Run Live Routing",
            type="primary",
            use_container_width=True,
        )

    if run_routing:
        st.session_state.case_id = create_incident_id(0, 0, "CASE")
        st.session_state.alert_status = "IDLE"
        st.session_state.confirmed_handoff = None
        st.session_state.timeline = []
        st.session_state.sent_at = None
        st.session_state.response_at = None
        st.session_state.reroute_message = None
        st.session_state.result = None

        with st.status("Preparing dispatch…", expanded=True) as status:
            try:
                if st.session_state.map_click:
                    crash_lat, crash_lon = st.session_state.map_click
                    st.write("Using the map-selected crash point.")
                else:
                    crash_lat, crash_lon = geocode_location(
                        st.session_state.location_text
                    )
                    st.write(
                        f"Location resolved: {crash_lat:.5f}, {crash_lon:.5f}."
                    )

                facilities, facility_status = fetch_hospitals(
                    crash_lat,
                    crash_lon,
                    radius_km * 1000,
                    custom_json,
                )
                st.write(facility_status)
                st.write("Computing road routes and travel times with OSRM…")
                ranked = route_to_facilities(crash_lat, crash_lon, facilities)
                routable = [
                    facility
                    for facility in ranked
                    if facility.get("minutes") is not None
                    and facility.get("km") is not None
                ]
                excluded_all = [
                    facility
                    for facility in routable
                    if facility.get("polytrauma_excluded")
                ]
                excluded = excluded_all if acuity == "RED" else []
                if acuity == "RED":
                    eligible = [
                        facility
                        for facility in routable
                        if not facility.get("polytrauma_excluded")
                    ]
                else:
                    eligible = routable

                tertiary = [
                    facility
                    for facility in eligible
                    if "TERTIARY" in classify_facility(facility)
                ]
                stabilization = [
                    facility
                    for facility in eligible
                    if "STABILIZATION" in classify_facility(facility)
                ]
                if not tertiary:
                    tertiary = [
                        facility
                        for facility in eligible
                        if facility not in stabilization
                    ]
                destination_candidates = list(tertiary) + [
                    facility
                    for facility in eligible
                    if facility not in tertiary and facility not in stabilization
                ]
                direct = tertiary[0] if tertiary else None

                decision = destination_decision(
                    acuity,
                    direct["minutes"] if direct else None,
                    direct["km"] if direct else None,
                    threshold_minutes=threshold_minutes,
                    threshold_km=threshold_km,
                )
                first_leg = None
                if decision.stabilization_required and direct and stabilization:
                    candidate = stabilization[0]
                    if (
                        candidate["minutes"] < direct["minutes"]
                        and candidate["km"] < direct["km"]
                    ):
                        first_leg = candidate
                    else:
                        decision = destination_decision(
                            acuity,
                            None,
                            None,
                            threshold_minutes=threshold_minutes,
                            threshold_km=threshold_km,
                        )
                elif decision.stabilization_required:
                    decision = destination_decision(
                        acuity,
                        None,
                        None,
                        threshold_minutes=threshold_minutes,
                        threshold_km=threshold_km,
                    )

                case_id = st.session_state.case_id
                actions = readiness_checklist(acuity, reasons)
                alert = build_1033_alert(
                    lat=crash_lat,
                    lon=crash_lon,
                    road_name=(direct or {}).get("road_name"),
                    acuity=acuity,
                    incident_id=case_id,
                )
                packet = build_readiness_packet(
                    lat=crash_lat,
                    lon=crash_lon,
                    acuity=acuity,
                    reasons=list(reasons),
                    transfer_type=decision.transfer_type,
                    eta_minutes=direct["minutes"] if direct else None,
                    destination_name=direct["name"] if direct else None,
                    stabilization_name=first_leg["name"] if first_leg else None,
                    incident_id=case_id,
                    mechanism=st.session_state.mechanism,
                    readiness_checklist=actions,
                )
                st.session_state.result = {
                    "crash": (crash_lat, crash_lon),
                    "case_id": case_id,
                    "ranked": ranked,
                    "tertiary": direct,
                    "destination_candidates": destination_candidates,
                    "stabilization": first_leg,
                    "stabilization_candidates": stabilization,
                    "excluded_polytrauma": excluded,
                    "decision": decision.as_dict(),
                    "acuity": acuity,
                    "reasons": list(reasons),
                    "mechanism": st.session_state.mechanism,
                    "alert": alert,
                    "packet": packet,
                    "facility_status": facility_status,
                }
                _record_timeline(
                    "112 Dispatched",
                    direct["name"] if direct else "No definitive destination found",
                )
                status.update(
                    label="Dispatch calculation complete",
                    state="complete",
                    expanded=False,
                )
                current_result = st.session_state.result
                map_center = current_result["crash"]
            except Exception as exc:
                st.session_state.result = None
                current_result = None
                status.update(
                    label="Dispatch calculation could not be completed",
                    state="error",
                    expanded=True,
                )
                st.error(f"{type(exc).__name__}: {exc}")

    current_result = st.session_state.result
    if current_result:
        map_center = current_result["crash"]

    fmap = folium.Map(
        location=list(map_center),
        zoom_start=11,
        control_scale=True,
        tiles="OpenStreetMap",
    )
    folium.Marker(
        list(map_center),
        tooltip="Crash location",
        icon=folium.Icon(color="red", icon="warning-sign"),
    ).add_to(fmap)
    if current_result:
        for facility, color, label in (
            (current_result["tertiary"], "#1B365D", "Definitive candidate"),
            (current_result["stabilization"], "#008C95", "Stabilization candidate"),
        ):
            if facility:
                folium.Marker(
                    [facility["lat"], facility["lon"]],
                    tooltip=f"{label}: {facility['name']}",
                ).add_to(fmap)
                if facility.get("route"):
                    AntPath(
                        locations=facility["route"],
                        color=color,
                        weight=4,
                        opacity=0.8,
                        dash_array=[8, 14],
                        delay=1000,
                    ).add_to(fmap)

    map_state = st_folium(
        fmap,
        height=460,
        use_container_width=True,
        returned_objects=["last_clicked"],
    )
    if map_state and map_state.get("last_clicked"):
        click = map_state["last_clicked"]
        new_pin = (float(click["lat"]), float(click["lng"]))
        if new_pin != st.session_state.map_click:
            st.session_state.map_click = new_pin
            st.info("Crash point updated. Run Live Routing to calculate routes.")

    metrics = st.columns(4)
    tier_class = {
        "RED": "badge-red",
        "YELLOW": "badge-yellow",
        "GREEN": "badge-green",
    }[acuity]
    tier_color = {
        "RED": "#C8102E",
        "YELLOW": "#D97706",
        "GREEN": "#15803D",
    }[acuity]
    metrics[0].markdown(
        f'<div class="section-card" style="border-left:4px solid {tier_color}">'
        f'<span class="badge {tier_class}">{acuity}</span><br><b>Acuity Tier</b></div>',
        unsafe_allow_html=True,
    )
    direct_eta = (
        f"{current_result['tertiary']['minutes']:.0f} min"
        if current_result and current_result["tertiary"]
        else "—"
    )
    stabilization_eta = (
        f"{current_result['stabilization']['minutes']:.0f} min"
        if current_result and current_result["stabilization"]
        else "—"
    )
    dispatch_mode = (
        "Two-Stage"
        if current_result["decision"]["stabilization_required"]
        else "Direct"
    ) if current_result else "Awaiting route"

    metrics[1].metric("Direct Tertiary ETA", direct_eta)
    metrics[2].metric("Stabilization ETA", stabilization_eta)
    metrics[3].metric("Dispatch Mode", dispatch_mode)

    if current_result:
        is_two_stage = current_result["decision"]["stabilization_required"]
        st.markdown(
            '<div class="section-title">DISPATCHED DESTINATION</div>',
            unsafe_allow_html=True,
        )
        destination_cols = st.columns(2 if is_two_stage else 1)
        direct = current_result["tertiary"]
        if direct:
            name = escape(direct["name"])
            capability = escape(classify_facility(direct))
            destination_cols[0].markdown(
                '<div class="section-card" style="border-left:5px solid #1B365D">'
                "<b>Definitive Tertiary Hospital</b><br>"
                f'<strong style="font-size:1.1rem">{name}</strong><br>'
                f'<span class="mono">{direct["km"]:.1f} km · '
                f'{direct["minutes"]:.0f} min</span><br>'
                f"<small>Capability: {capability}</small></div>",
                unsafe_allow_html=True,
            )
        else:
            destination_cols[0].warning(
                "No definitive hospital route is available for this incident."
            )

        if is_two_stage:
            first_leg = current_result["stabilization"]
            if first_leg:
                destination_cols[1].markdown(
                    '<div class="section-card" style="border-left:5px solid #008C95">'
                    "<b>Stage 1 Stabilization Facility</b><br>"
                    f'<strong style="font-size:1.1rem">{escape(first_leg["name"])}</strong><br>'
                    f'<span class="mono">{first_leg["km"]:.1f} km · '
                    f'{first_leg["minutes"]:.0f} min</span><br>'
                    f"<small>Capability: {escape(classify_facility(first_leg))}</small></div>",
                    unsafe_allow_html=True,
                )
            else:
                destination_cols[1].warning(
                    "Two-stage rule triggered, but no eligible faster stabilization facility was found."
                )

        alert = current_result["alert"]
        st.markdown(
            '<div class="section-card" style="padding:10px 14px">'
            "<b>NHAI 1033 Patrol &amp; Tow Clearance</b> · "
            f'<span class="mono">{escape(alert["case_id"])}</span> · '
            f'{escape(alert["priority"])} · {escape(alert["roadName"])} · '
            f'{alert["carriagewayPoint"]["latitude"]:.5f}, '
            f'{alert["carriagewayPoint"]["longitude"]:.5f}</div>',
            unsafe_allow_html=True,
        )

        if current_result["excluded_polytrauma"]:
            with st.expander("View excluded specialty facilities", expanded=False):
                for facility in current_result["excluded_polytrauma"]:
                    st.caption(
                        f'{facility["name"]} — '
                        f'{facility.get("polytrauma_exclusion_reason", "Excluded for polytrauma")}'
                    )

        verdict = "Two-Stage Stabilization" if is_two_stage else "Direct Routing"
        st.markdown(
            '<div class="section-card" style="padding:10px 14px">'
            f'<span class="badge badge-navy">{verdict}</span> '
            "<b>What is Two-Stage Stabilization?</b> When the definitive center is beyond "
            "the configured threshold, stabilize first at a nearer eligible facility, "
            "then transfer onward.</div>",
            unsafe_allow_html=True,
        )
        _feedback_banner()
    else:
        st.markdown(
            '<div class="section-title">DISPATCHED DESTINATION</div>',
            unsafe_allow_html=True,
        )
        st.caption("Run Live Routing to select and display a destination.")

    st.markdown(
        '<div class="route-legend">'
        '<span class="legend-item"><i class="legend-line"></i> Navy · definitive route</span>'
        '<span class="legend-item"><i class="legend-line teal"></i> Teal dashed · stabilization route</span>'
        "</div>",
        unsafe_allow_html=True,
    )
    if not current_result:
        st.caption(
            "The map is ready. Set the crash point and select Run Live Routing to compute real routes and ETAs."
        )


with er_tab:
    st.markdown(
        '<div class="section-title">Receiving status</div>',
        unsafe_allow_html=True,
    )
    result_for_er = st.session_state.result
    confirmed = st.session_state.confirmed_handoff

    if confirmed:
        st.success(
            f"Pre-arrival alert confirmed · Case {confirmed['incident_id']} · "
            f"{confirmed['acuity']}"
        )
        checklist = confirmed["checklist"]
        packet_source = confirmed
    else:
        if st.session_state.alert_status == "IDLE":
            st.info(
                "No active pre-arrival alert. Waiting for EMT Field Tablet to transmit an incident."
            )
        else:
            st.info(f"Alert status: {st.session_state.alert_status}")
        checklist = (
            result_for_er["packet"]["suggestedReadinessChecklist"]
            if result_for_er
            else []
        )
        packet_source = None

    st.markdown(
        '<div class="section-card"><b>Alert state:</b> '
        f'<span class="badge badge-navy">{st.session_state.alert_status}</span></div>',
        unsafe_allow_html=True,
    )

    accept_col, divert_col = st.columns(2)
    buttons_enabled = (
        st.session_state.alert_status == "SENT"
        and result_for_er is not None
    )
    if accept_col.button(
        "Accept Incoming",
        use_container_width=True,
        disabled=not buttons_enabled,
    ):
        hospital_name = (result_for_er.get("tertiary") or {}).get(
            "name", "No assigned hospital"
        )
        st.session_state.alert_status = "ACCEPTED"
        st.session_state.response_at = _record_timeline(
            "ER Accepted", hospital_name
        )
        st.rerun()

    if divert_col.button(
        "Divert (No Bed/CT)",
        use_container_width=True,
        disabled=not buttons_enabled,
    ):
        old_facility = result_for_er.get("tertiary")
        old_hospital = (old_facility or {}).get("name", "No assigned hospital")
        next_hospital = next(
            (
                facility
                for facility in result_for_er.get("destination_candidates", [])
                if old_facility is None or not _same_facility(facility, old_facility)
            ),
            None,
        )
        st.session_state.alert_status = "DIVERTED"

        if next_hospital:
            result_for_er["tertiary"] = next_hospital
            rerouted_name = next_hospital["name"]
            decision = destination_decision(
                result_for_er["acuity"],
                next_hospital["minutes"],
                next_hospital["km"],
                threshold_minutes=threshold_minutes,
                threshold_km=threshold_km,
            )
            next_stabilization = None
            if decision.stabilization_required:
                for candidate in result_for_er.get("stabilization_candidates", []):
                    if (
                        candidate["minutes"] < next_hospital["minutes"]
                        and candidate["km"] < next_hospital["km"]
                    ):
                        next_stabilization = candidate
                        break
                if next_stabilization is None:
                    decision = destination_decision(
                        result_for_er["acuity"],
                        None,
                        None,
                        threshold_minutes=threshold_minutes,
                        threshold_km=threshold_km,
                    )

            result_for_er["stabilization"] = next_stabilization
            result_for_er["decision"] = decision.as_dict()
            result_for_er["packet"] = build_readiness_packet(
                lat=result_for_er["crash"][0],
                lon=result_for_er["crash"][1],
                acuity=result_for_er["acuity"],
                reasons=result_for_er["reasons"],
                transfer_type=decision.transfer_type,
                eta_minutes=next_hospital["minutes"],
                destination_name=rerouted_name,
                stabilization_name=(
                    next_stabilization["name"] if next_stabilization else None
                ),
                incident_id=st.session_state.case_id,
                mechanism=result_for_er["mechanism"],
                readiness_checklist=result_for_er["packet"][
                    "suggestedReadinessChecklist"
                ],
            )
            st.session_state.reroute_message = (
                f"DIVERTED by {old_hospital} — Rerouting Case "
                f"{st.session_state.case_id} to {rerouted_name}."
            )
            timeline_detail = f"{old_hospital} → {rerouted_name}"
        else:
            st.session_state.reroute_message = None
            timeline_detail = (
                f"{old_hospital} — no eligible alternate hospital found"
            )

        st.session_state.response_at = _record_timeline(
            "ER Diverted", timeline_detail
        )
        st.rerun()

    st.markdown(
        '<div class="section-title">ER Readiness Checklist</div>',
        unsafe_allow_html=True,
    )
    if checklist:
        for index, action in enumerate(checklist):
            st.checkbox(
                action,
                key=f"er_ready_{st.session_state.case_id}_{index}_{action}",
            )
    else:
        st.caption(
            "The flag-specific checklist will appear after EMT confirmation or dispatch calculation."
        )

    result_for_er = st.session_state.result
    if result_for_er:
        packet = result_for_er["packet"]
        if packet_source:
            packet = build_readiness_packet(
                lat=result_for_er["crash"][0],
                lon=result_for_er["crash"][1],
                acuity=packet_source["acuity"],
                reasons=packet_source["reasons"],
                transfer_type=result_for_er["decision"]["transfer_type"],
                eta_minutes=(
                    result_for_er["tertiary"]["minutes"]
                    if result_for_er["tertiary"]
                    else None
                ),
                destination_name=(
                    result_for_er["tertiary"]["name"]
                    if result_for_er["tertiary"]
                    else None
                ),
                stabilization_name=(
                    result_for_er["stabilization"]["name"]
                    if result_for_er["stabilization"]
                    else None
                ),
                incident_id=packet_source["incident_id"],
                mechanism=packet_source["mechanism"],
                readiness_checklist=packet_source["checklist"],
            )
        with st.expander("View / Download Technical Handoff JSON"):
            st.json(packet)
            st.download_button(
                "Download readiness JSON",
                to_json(packet),
                file_name="prearrival-readiness.json",
                mime="application/json",
            )
    else:
        with st.expander("View / Download Technical Handoff JSON"):
            st.caption(
                "Run Live Routing to generate the location, route, and technical handoff bundle."
            )


st.markdown(
    '<div class="section-title">Incident Timeline</div>',
    unsafe_allow_html=True,
)
timeline_by_event = {
    event["event"]: event for event in st.session_state.timeline
}
response_event = (
    timeline_by_event.get("ER Accepted")
    or timeline_by_event.get("ER Diverted")
)
timeline_stages = [
    ("112 Dispatched", timeline_by_event.get("112 Dispatched")),
    ("EMT Alert Sent", timeline_by_event.get("EMT Alert Sent")),
    ("ER Accepted / Diverted", response_event),
]
timeline_cols = st.columns(3)
for col, (label, event) in zip(timeline_cols, timeline_stages):
    if event:
        col.markdown(
            f'<div class="section-card"><b>{escape(label)}</b><br>'
            f'<span class="mono">{escape(event["time"])}</span><br>'
            f'{escape(event["detail"])}</div>',
            unsafe_allow_html=True,
        )
    else:
        col.markdown(
            f'<div class="section-card"><b>{escape(label)}</b><br>'
            '<span style="color:#667085">Waiting</span></div>',
            unsafe_allow_html=True,
        )