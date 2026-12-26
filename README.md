# ERSS-Bridge
**Two-Stage Stabilization & Pre-Arrival Trauma Handoff Middleware**  
*IIT Madras CoERS Road Safety Hackathon 2027 · Theme 03: Emergency Care that Saves Crash Victims*

> **Hackathon Proof of Concept Notice:** This is a software simulation prototype built for demonstration and evaluation — not for live clinical dispatch. Road geometry and hospital locations are fetched live from OpenStreetMap; trauma capability tags are representative/simulated pending ABDM HFR/OT API onboarding. Clinical rules reflect published MoHFW guidelines for simulation purposes only.

---

## 1. Theme and Problem
**Theme 03 — Emergency Care that Saves Crash Victims.**  
On Indian highways and semi-urban corridors, critically injured road-crash victims often lose the golden hour due to two systemic bottlenecks:
1. **Blind routing to unreachable or wrong-tier facilities** (either bypassing closer stabilizing hospitals when a Level-1 trauma center is >30 min away, or routing polytrauma victims to narrow specialty clinics).
2. **Zero structured pre-arrival handoff** between the 112 Emergency Response Support System (ERSS), ambulance EMTs, and the receiving Emergency Room (ER), causing delays in blood, airway, CT, and surgical readiness upon arrival.

## 2. Solution Overview
**ERSS-Bridge** is a zero-login, push-based middleware prototype connecting three existing operational roles around a single locked incident (`case_id`):
- **112 Dispatcher Console:** Computes real directed road routes, applies the 30-min / 50-km Two-Stage Stabilization rule, displays the winning destination clearly, and emits a parallel **NHAI 1033** highway patrol/clearance alert.
- **EMT Field Tablet:** Performs deterministic **MoHFW X-ABCDE** triage (`RED` / `YELLOW` / `GREEN`), records Mechanism of Injury, and pushes a pre-arrival alert (`IDLE → SENT`).
- **Receiving ER Desk:** Displays a gated, flag-specific **Readiness Checklist**, allows **Accept Incoming** or **Divert (No Bed/CT)** actions (`ACCEPTED` / `DIVERTED`), and feeds status updates back to both Dispatcher and EMT in real time.

## 3. How It Works
- **Routing Engine (`router.py`):** Uses the public **OSRM HTTP API** (`router.project-osrm.org`) over real OpenStreetMap directed road networks (respecting one-way divided highways and U-turns).
- **Hospital Lookup (`router.py`):** Queries **3 free Overpass mirrors** sequentially (`overpass-api.de`, `overpass.kumi.systems`, `lz4.overpass-api.de`) with automatic radius expansion, falling back to **Photon API** (`photon.komoot.io`) when Overpass is congested.
  - Rejects road/street names erroneously returned as locations (`Road`, `Lane`, `Street`, `Marg`).
  - Excludes narrow single-specialty clinics (`urology`, `eye`, `dental`, `maternity`, `ivf`, `derma`, `ent`, `dialysis`, etc.) from **RED / polytrauma** definitive destinations.
  - Enforces a Two-Stage sanity rule: Stage 1 stabilization is never selected if its road ETA ≥ definitive tertiary ETA.
- **Clinical Logic (`triage_protocol.py` & `handoff.py`):** Maps each specific `X`, `A/B`, `C`, `D` (RED), `YELLOW` (fracture/moderate), and `GREEN` (minor) trigger to distinct ER readiness actions, generating two shared-ID JSON payloads:
  1. Pseudo-anonymized HL7/FHIR-inspired Pre-Arrival Readiness Bundle (`piiIncluded: false`).
  2. Parallel **NHAI 1033** carriageway-snapped scene-clearance alert.
- **State Machine & UI (`app.py`, `.streamlit/config.toml`):** Styled as an institutional Indian Government / NIC / ERSS-112 portal using `st.session_state` (`IDLE → SENT → ACCEPTED / DIVERTED`) so all three tabs remain synchronized across the active incident.

## 4. Setup and Run
```bash
# 1. Install dependencies (using uv or pip)
uv pip install -r requirements.txt

# 2. Run the application locally
streamlit run app.py
```
*(If using a virtual environment directly without activation: `/path/to/.venv/bin/streamlit run app.py`)*

The app opens at `http://localhost:8501`. Use the **Sample 1 (Remote NH-66 Crash)** or **Sample 2 (Urban Crash)** buttons in the left rail, or enter any Indian city/highway or `lat, lon` coordinate.

## 5. Data or Components
All components run on **free, zero-key public APIs** (total cost: **₹0**):
| Component | Source / Tool | Cost |
| :--- | :--- | :--- |
| Road-network routing | OSRM Public API (OpenStreetMap) | ₹0 |
| Hospital discovery | Overpass API (3 mirrors) + Photon API | ₹0 |
| Geocoding | Nominatim (`geopy`) + direct `lat, lon` | ₹0 |
| Interactive map | `streamlit-folium` / Leaflet / `AntPath` | ₹0 |
| Web framework | Streamlit + custom NIC-style CSS | ₹0 |

*Datasets / Standards referenced:* MoHFW Sept 2026 Pre-Hospital Care SOP (X-ABCDE), MHA ERSS 2.0 dispatch architecture, NHAI 1033 Incident Management System (IMS).

## 6. Results
- **Tested Locations:** Validated across urban, semi-urban, and highway coordinates including **Pune** (correctly routed to *Sassoon Hospital*), **Bengaluru** (MG Road → *Victoria Hospital*), **Chennai / IIT Madras** (filtered out non-trauma road hits and single-specialty *Chennai Urology and Robotics Institute* for RED polytrauma), and **Salem, Tamil Nadu**.
- **Performance:** Route computation and map rendering generally complete in **~1–3 seconds** via OSRM (down from 25+ s Overpass graph timeouts).
- **End-to-End State Verification:** Verified `IDLE` gating on the ER Desk (blocks premature accepts), `SENT` propagation from EMT Tablet, and live `ACCEPTED` / `DIVERTED` reroute banners across all 3 tabs.
- **Known Limitations (Where It Fails):**
  - OpenStreetMap `amenity=hospital` tags do not verify real-time bed counts, CT scanner uptime, blood bank stock, or live specialist staffing — ABDM/HFR institutional APIs are required for live deployment.
  - Some rural Indian hospitals lack `name` tags in OSM (displayed as `Unnamed Hospital (lat, lon)`).
  - OSRM returns modeled free-flow road ETAs, not live traffic-adjusted travel times.
  - Public Overpass mirrors occasionally rate-limit heavy queries during peak load.

## 7. Demo and Pitch Links
- **Demo Video (≤ 2 min, Google Drive):** *https://drive.google.com/file/d/1WAw8marXyqZnVIlMskPcZNbgyzx5AUun/view?usp=share_link*
- **Pitch Deck (PDF/PPT, ≤ 50 MB, Google Drive):** *https://docs.google.com/presentation/d/1LEe5QoRc7HknD-jAVIh80MlF1ZD7ZWLG/edit?usp=sharing&ouid=104678472378239054876&rtpof=true&sd=true *
## 8. Team
- **Aryan Prakash Kotian** ([@aryanpkcodes](https://github.com/aryanpkcodes)) — System architecture, routing/GIS pipeline (`router.py`), triage protocol & state-machine implementation (`triage_protocol.py`, `handoff.py`, `app.py`), UI/UX design.
- **Naman Shettigar** ([@codingwithnsh](https://github.com/codingwithnsh)) — Clinical rules mapping, MoHFW SOP integration, pre-arrival handoff logic, and ER readiness checklist design.