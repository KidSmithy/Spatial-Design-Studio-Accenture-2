# Test Infrastructure & Specification Document (TEST_INFRA.md)

> **Superseded.** This document describes an earlier design of the project and no longer matches the code. It is kept for history only. For the current design see [docs/architecture.md](../architecture.md).

**Project**: Civil Construction Site Clearance Synthesis Platform  
**Target User Persona**: Lead Resident Technical Officer (RTO)  
**Standard Test Runner**: `python -m unittest backend/tests/test_backend.py`  
**Integrity Standard**: Strict Black-Box / Ground Truth Specification Derivation (Zero Facade Tests)

---

## 1. Overview & Test Architecture

The civil construction site clearance synthesis platform ingests two 1-year time-lapse video feeds (`video1.mp4` and `video2.mp4`), aligns them chronologically, adjudicates multi-camera parallax and roadside tree canopy occlusions using Google ADK and Gemini 3.8 Flash, and delivers on-demand forensic daily investigations with 5.5-second MP4 video playback.

The test infrastructure employs a rigorous **4-Tier Verification Methodology**:
- **Tier 1: Feature Coverage**: Comprehensive black-box coverage (>=5 test cases per feature) across REST endpoints, OpenCV 1280x720 video slicing, 52-week calendar alignment, and the Google ADK Dispute Arbiter.
- **Tier 2: Boundary & Corner Cases**: Stress-testing edge conditions (>=5 per feature) including project boundary dates (2025-10-09, 2026-10-27), Camera 2 offline gap intervals (2025-10-09 to 2025-10-24), out-of-bounds dates, empty/null payloads, and exact disparity thresholds (15.0%).
- **Tier 3: Cross-Feature Interactions**: Pairwise and multi-service interaction tests (e.g. date seek + missing camera badging, disparity + canopy foliage adjudication, 5.5s slicing + Gemini dynamic analysis).
- **Tier 4: Real-World Scenarios**: Full operational workflows mirroring the daily forensic audits of the Lead Resident Technical Officer (RTO), 52-week clearance velocity trajectory, and TREEMOVER.COM tree protection certification.

---

## 2. Authoritative Output Derivation Matrix

Every test assertion in this infrastructure is strictly grounded in an authoritative source:

| Feature / Metric | Authoritative Ground Truth Source | Verified Value / Rule |
|---|---|---|
| **Video 1 (Camera 1)** | `video1.mp4` file metadata via OpenCV | Native 1280x720, 30.0 fps, 60,237 frames (~2007.9s duration), elevated mast view |
| **Video 2 (Camera 2)** | `video2.mp4` file metadata via OpenCV | Native 1280x720, 30.0 fps, 57,361 frames (~1912.0s duration), roadside view with canopy foliage |
| **Daily Shift Duration** | `ORIGINAL_REQUEST.md` R5 & `PROJECT.md` § Architecture | Exactly 5.50 seconds of video = 1 real-world shift day (165 frames @ 30 fps) |
| **Project Timeline** | OCR timestamps on video frames | 365 recorded days: Start date `2025-10-09`, End date `2026-10-27` |
| **Camera 2 Outage Gap** | OCR timestamps on `video2.mp4` & `ORIGINAL_REQUEST.md` R2 | `2025-10-09` through `2025-10-24` (16 days). Status: `FEED_OFFLINE_MISSING`, Cam 1 authoritative |
| **KPI Schema & Metrics** | `PROJECT.md` § Interface Contracts (GET `/api/kpi`) | `overall_clearance_percent`, `total_trees_boxed` (TREEMOVER.COM), `perspective_agreement_percent`, `active_gap_count` |
| **Timeline Milestones** | `PROJECT.md` § Interface Contracts (GET `/api/timeline`) | Exactly 52 chronological weeks, week number 1..52, cam1_status, cam2_status |
| **Investigate Payload** | `PROJECT.md` § Interface Contracts (POST `/api/investigate`) | Date, `video_url` pointing to 5.5s clip in `/media/clips/`, `duration_seconds: 5.5`, `resolution: "1280x720"`, dynamic machinery analysis |
| **Dispute Arbiter** | `ORIGINAL_REQUEST.md` R4 & `PROJECT.md` § Architecture | Triggered when `\|Cam1 - Cam2\| > 15%` or canopy occlusion reported; adjudicates Cam 1 authoritative |
| **Image Fidelity** | `ORIGINAL_REQUEST.md` R3 | JPEG quality 95, 1280x720 uncompressed frames preserving "TREEMOVER.COM" legible text |

---

## 3. Tier 1: Feature Coverage Specifications (>=5 per Feature)

### Feature 1: REST API Endpoints

#### Test 1.1: KPI Endpoint Success (`test_kpi_endpoint_success`)
- **Input**: HTTP GET `/api/kpi`
- **Derivation**: `PROJECT.md` lines 52-73
- **Expected Assertions**:
  - HTTP Status: `200 OK`
  - Response contains numeric `overall_clearance_percent` (or `overall_clearance_pct`) between `0.0` and `100.0`.
  - Response contains integer `total_trees_boxed` > 0.
  - Response contains numeric `perspective_agreement_percent` (or `perspective_agreement_pct`) between `0.0` and `100.0`.
  - Response contains integer `active_gap_count` >= 1.
  - Tree mover status or certification is present.

#### Test 1.2: 52-Week Timeline Chronology (`test_timeline_milestones_structure`)
- **Input**: HTTP GET `/api/timeline`
- **Derivation**: `PROJECT.md` lines 75-96
- **Expected Assertions**:
  - HTTP Status: `200 OK`
  - `milestones` array contains exactly 52 items (representing 52 chronological project weeks).
  - Every milestone contains `week` (1 to 52 in strict ascending order), `date` (YYYY-MM-DD), `cam1_status`, and `cam2_status`.
  - Start date corresponds to project start in October 2025; end date corresponds to October 2026.

#### Test 1.3: On-Demand Forensic Daily Seek (`test_investigate_valid_date`)
- **Input**: HTTP POST `/api/investigate` with body `{"date": "2025-10-14", "query": "Inspect excavator activity and tree root trenching"}`
- **Derivation**: `ORIGINAL_REQUEST.md` lines 30-35, 44; `PROJECT.md` lines 98-123
- **Expected Assertions**:
  - HTTP Status: `200 OK`
  - Response `date` equals `"2025-10-14"`.
  - Response `video_url` starts with `"/media/clips/"` and ends with `".mp4"`.
  - Response `duration_seconds` equals `5.5` (+/- 0.1s tolerance).
  - Response `resolution` equals `"1280x720"`.
  - Response contains machinery analysis object reporting active machinery, worker presence, and tree containment status.

#### Test 1.4: Static Media Progressive Delivery (`test_media_streaming_and_frames`)
- **Input**: HTTP GET `/media/frames/cam1_2025-10-14.jpg` (or generated clip)
- **Derivation**: `PROJECT.md` lines 142-144, 253-256
- **Expected Assertions**:
  - HTTP Status: `200 OK` or `206 Partial Content` (for byte-range requests).
  - Content-Type is `image/jpeg` or `video/mp4`.
  - File bytes are non-empty and accessible.

#### Test 1.5: CORS & Preflight Compliance (`test_cors_headers`)
- **Input**: HTTP OPTIONS `/api/kpi` with headers `Origin: http://localhost:5173`, `Access-Control-Request-Method: GET`
- **Derivation**: `ORIGINAL_REQUEST.md` R1; `PROJECT.md` lines 15, 131
- **Expected Assertions**:
  - HTTP Status: `200 OK`
  - Header `access-control-allow-origin` is present and permits frontend origin.

---

### Feature 2: OpenCV Native 1280x720 Video Slicing & Quality Preservation

#### Test 2.1: Native 1280x720 Dimensions (`test_video_slice_native_resolution`)
- **Input**: Slice generated for date `2025-10-14`
- **Derivation**: `ORIGINAL_REQUEST.md` R3 ("100% native 1280x720 resolution")
- **Expected Assertions**:
  - Inspect generated MP4 using OpenCV `cv2.VideoCapture`:
  - `cap.get(cv2.CAP_PROP_FRAME_WIDTH) == 1280.0`
  - `cap.get(cv2.CAP_PROP_FRAME_HEIGHT) == 720.0` (zero downscaling or aspect distortion).

#### Test 2.2: Exact 5.5-Second Shift Duration (`test_video_slice_duration_and_frames`)
- **Input**: Slice generated for date `2025-10-14`
- **Derivation**: `ORIGINAL_REQUEST.md` R5; Explorer Survey 1 § 1.4
- **Expected Assertions**:
  - Total frames sliced == 165 frames (+/- 2 frames boundary tolerance).
  - Frame rate == 30.0 fps (+/- 0.1 fps).
  - Effective duration == 5.5 seconds.

#### Test 2.3: High-Fidelity Keyframe Extraction at JPEG Quality 95 (`test_keyframe_quality_preservation`)
- **Input**: Keyframe extraction invocation for milestone date
- **Derivation**: `ORIGINAL_REQUEST.md` R3; `PROJECT.md` line 31
- **Expected Assertions**:
  - Keyframe image written with JPEG quality 95.
  - Image file exists on disk, dimensions are exactly 1280x720, file size > 30 KB.
  - No compression artifacting blurring fine features like tree containment text.

#### Test 2.4: Video Slicing Idempotency & Caching (`test_video_slice_caching_idempotency`)
- **Input**: Sequential slice requests for the same date `2025-10-14`
- **Derivation**: Explorer Survey 2 § 2.4
- **Expected Assertions**:
  - First invocation creates `clips/investigate_2025-10-14.mp4` in the Google Cloud Storage bucket (or `clip_2025-10-14.mp4`).
  - Second invocation detects existing clip on disk, reuses path without re-encoding, and completes in < 50ms.
  - File integrity and modification timestamp remain valid.

#### Test 2.5: Frame Offset Mathematical Accuracy (`test_slicer_seek_offset_calculation`)
- **Input**: Day index calculation for Day 0 (2025-10-09), Day 5 (2025-10-14), Day 100
- **Derivation**: Explorer Survey 1 § 2.2; Start Frame = $D \times 165$
- **Expected Assertions**:
  - Day 0 maps to frame 0 (start second 0.0s).
  - Day 5 (2025-10-14) maps to frame 825 or ~second 27.5–30.5s.
  - Verified against OpenCV frame seeker.

---

### Feature 3: Calendar Alignment & Missing Feed Handling

#### Test 3.1: Cam 2 Gap Badging During Outage (`test_calendar_cam2_gap_badging`)
- **Input**: Query dates between 2025-10-09 and 2025-10-24 (e.g. 2025-10-14)
- **Derivation**: `ORIGINAL_REQUEST.md` R2; `PROJECT.md` lines 20, 65, 87
- **Expected Assertions**:
  - `cam2_status` strictly equals `"FEED_OFFLINE_MISSING"`.
  - `cam1_status` strictly equals `"ACTIVE"`.
  - `cam2_frame_url` is `None` / `null`.

#### Test 3.2: Cam 2 Active State Post-Outage (`test_calendar_cam2_active_after_gap`)
- **Input**: Query dates after 2025-10-25 (e.g. 2025-11-20 or Week 8)
- **Derivation**: Explorer Survey 1 § 1.5; `PROJECT.md` line 204
- **Expected Assertions**:
  - `cam2_status` strictly equals `"ACTIVE"`.
  - `cam1_status` strictly equals `"ACTIVE"`.
  - Both `cam1_frame_url` and `cam2_frame_url` are non-null string URLs.

#### Test 3.3: Cam 1 Ground Truth Unbroken Coverage (`test_calendar_cam1_continuous_coverage`)
- **Input**: Iterate all 52 milestone weeks from GET `/api/timeline`
- **Derivation**: `ORIGINAL_REQUEST.md` R2; `PROJECT.md` line 20
- **Expected Assertions**:
  - `cam1_status == "ACTIVE"` for 100% of the 52 weeks (zero offline gaps for Camera 1).
  - Cam 1 elevated vantage point is available for every single milestone.

#### Test 3.4: 52-Week Calendar Span & Temporal Monotonicity (`test_timeline_chronological_span`)
- **Input**: Dates extracted from 52 milestones
- **Derivation**: `PROJECT.md` lines 79-81
- **Expected Assertions**:
  - Milestone 1 date is `2025-10-09` (or `2025-10-14` Week 1 mid-week).
  - Milestone 52 date is `2026-10-23` or `2026-10-27`.
  - Date for Milestone $N+1$ is strictly greater than date for Milestone $N$.

#### Test 3.5: Total Project Days & 5.5s Duration Correlation (`test_project_duration_correlation`)
- **Input**: Total days in calendar service vs video duration
- **Derivation**: Explorer Survey 1 § 1.1; 365 days * 5.5s = 2007.5 seconds
- **Expected Assertions**:
  - Calculated duration matches `video1.mp4` total duration of 2007.9 seconds within < 0.1% tolerance.

---

### Feature 4: Agentic Engine & Dispute Arbiter

#### Test 4.1: Dispute Arbiter on Cam 2 Offline (`test_arbiter_cam2_offline_verdict`)
- **Input**: Calendar service date within Oct 9–24, 2025 (e.g. 2025-10-14)
- **Derivation**: `ORIGINAL_REQUEST.md` R2; `PROJECT.md` lines 91-92, 198
- **Expected Assertions**:
  - Arbiter verdict is `"CAMERA_1_AUTHORITATIVE"` (or `"CAM2_OFFLINE_CAM1_AUTHORITATIVE"`).
  - Arbiter notes/reasoning mentions Camera 2 offline / unmounted roadside telemetry during tree-boxing.

#### Test 4.2: Dispute Arbiter on Disparity > 15% (`test_arbiter_disparity_exceeds_threshold`)
- **Input**: Cam 1 clearance = 45.0%, Cam 2 clearance = 28.0% (Disparity = 17.0% > 15%)
- **Derivation**: `ORIGINAL_REQUEST.md` R4 ("Triggered whenever |Cam1 - Cam2| > 15%"); `PROJECT.md` lines 208, 213
- **Expected Assertions**:
  - Arbiter verdict designates Camera 1 authoritative (`"DISPUTE_CAM1_AUTHORITATIVE"` or `"CAMERA_1_AUTHORITATIVE"`).
  - Arbiter reasoning confirms disparity exceeded 15% threshold.

#### Test 4.3: Dispute Arbiter on Roadside Canopy Foliage Occlusion (`test_arbiter_foliage_occlusion`)
- **Input**: Cam 1 clearance = 60.0%, Cam 2 clearance = 52.0% (Disparity = 8.0% <= 15%), but Cam 2 reports `foliage_occlusion = True`
- **Derivation**: `ORIGINAL_REQUEST.md` R4; Explorer Survey 1 § 1.2
- **Expected Assertions**:
  - Arbiter verdict adjudicates in favor of Camera 1 elevated viewpoint.
  - Arbiter cites roadside foliage/canopy obstruction obscuring ground surface.

#### Test 4.4: Concurrent Agreement when Disparity <= 15% (`test_arbiter_concurrent_agreement`)
- **Input**: Cam 1 clearance = 70.0%, Cam 2 clearance = 66.0% (Disparity = 4.0% <= 15%), no occlusion
- **Derivation**: Explorer Survey 2 § 2.3
- **Expected Assertions**:
  - Arbiter verdict is `"CONCURRENT_AGREEMENT"`.
  - Consensus ground truth accepted.

#### Test 4.5: Deterministic Fallback on Gemini Offline/Unset Key (`test_agent_offline_fallback`)
- **Input**: Agent evaluation invocation with empty/mock `GEMINI_API_KEY`
- **Derivation**: Explorer Survey 2 § 2.5
- **Expected Assertions**:
  - System executes without raising unhandled exceptions or crashing.
  - Returns deterministic, valid domain analysis matching schema.

---

## 4. Tier 2: Boundary & Corner Cases (>=5 per Feature/Area)

### Boundary Group 1: Calendar & Date Boundaries

#### Test B1.1: Project Start Date Boundary (`test_boundary_start_date`)
- **Input**: POST `/api/investigate` with `{"date": "2025-10-09"}`
- **Derivation**: Earliest recorded timestamp in `video1.mp4`
- **Expected Assertions**: Returns 200 OK, frame offset = 0, valid 5.5s clip.

#### Test B1.2: Project End Date Boundary (`test_boundary_end_date`)
- **Input**: POST `/api/investigate` with `{"date": "2026-10-27"}` (or `2026-10-23`)
- **Derivation**: Final recorded timestamp in `video1.mp4` and `video2.mp4`
- **Expected Assertions**: Returns 200 OK, seeks to final shift frames, valid 5.5s clip.

#### Test B1.3: Cam 2 Transition Boundary Dates (`test_boundary_cam2_transition`)
- **Input**: Date `2025-10-24` (final outage day) vs `2025-10-25` (first active day for Cam 2)
- **Derivation**: Explorer Survey 1 § 1.5; Explorer Survey 2 § 1.3
- **Expected Assertions**:
  - `2025-10-24` has `cam2_status == "FEED_OFFLINE_MISSING"`.
  - `2025-10-25` has `cam2_status == "ACTIVE"`.

#### Test B1.4: Pre-Project Out-of-Bounds Date (`test_boundary_pre_project_date`)
- **Input**: POST `/api/investigate` with `{"date": "2025-10-01"}` (before start)
- **Derivation**: Domain boundary rules
- **Expected Assertions**: Returns HTTP `400 Bad Request` or clamp-handled error with informative message.

#### Test B1.5: Post-Project Out-of-Bounds Date (`test_boundary_post_project_date`)
- **Input**: POST `/api/investigate` with `{"date": "2026-11-15"}` (after conclusion)
- **Derivation**: Domain boundary rules
- **Expected Assertions**: Returns HTTP `400 Bad Request` or clamp-handled error with informative message.

#### Test B1.6: Malformed Date Formats (`test_boundary_malformed_date_strings`)
- **Input**: `{"date": "10-14-2025"}`, `{"date": "2025/10/14"}`, `{"date": "invalid-string"}`, `{"date": ""}`
- **Derivation**: ISO 8601 validation contract (YYYY-MM-DD required)
- **Expected Assertions**: Returns HTTP `422 Unprocessable Entity` or `400 Bad Request`.

---

### Boundary Group 2: Empty, Null & Extreme Payloads

#### Test B2.1: Empty JSON Request Body (`test_payload_empty_body`)
- **Input**: POST `/api/investigate` with body `{}`
- **Expected Assertions**: HTTP `422 Unprocessable Entity` (FastAPI Pydantic validation failure on missing `date`).

#### Test B2.2: Null Date Field (`test_payload_null_date`)
- **Input**: POST `/api/investigate` with body `{"date": null}`
- **Expected Assertions**: HTTP `422 Unprocessable Entity`.

#### Test B2.3: Empty Query String (`test_payload_empty_query_string`)
- **Input**: POST `/api/investigate` with body `{"date": "2025-10-14", "query": ""}`
- **Expected Assertions**: HTTP `200 OK`; falls back to default general forensic inspection query.

#### Test B2.4: Extreme Query String Length (`test_payload_extreme_query_length`)
- **Input**: POST `/api/investigate` with body `{"date": "2025-10-14", "query": "A" * 8000}`
- **Expected Assertions**: System does not crash with memory error or stack overflow; returns 200 OK or 422 if truncated/rejected.

#### Test B2.5: Special Characters & Injection Strings (`test_payload_special_characters_injection`)
- **Input**: POST `/api/investigate` with `{"date": "2025-10-14", "query": "<script>alert('xss')</script> ' OR 1=1; --"}`
- **Expected Assertions**: HTTP `200 OK`; query safely treated as literal text; output contains no unescaped execution artifacts.

---

### Boundary Group 3: Disparity Threshold Boundaries

#### Test B3.1: Disparity Exactly at Boundary (`test_disparity_exactly_15_percent`)
- **Input**: Cam 1 = 50.0%, Cam 2 = 35.0% (`\|50.0 - 35.0\| == 15.0%`)
- **Derivation**: Rule `\|Cam1 - Cam2\| > 15.0%` (strictly greater)
- **Expected Assertions**: Concurrent agreement (`CONCURRENT_AGREEMENT`) since disparity does not exceed 15.0%.

#### Test B3.2: Disparity Sightly Above Boundary (`test_disparity_15_point_1_percent`)
- **Input**: Cam 1 = 50.0%, Cam 2 = 34.9% (`\|50.0 - 34.9\| == 15.1%`)
- **Expected Assertions**: Dispute triggered, Camera 1 authoritative.

#### Test B3.3: Disparity Slightly Below Boundary (`test_disparity_14_point_9_percent`)
- **Input**: Cam 1 = 50.0%, Cam 2 = 35.1% (`\|50.0 - 35.1\| == 14.9%`)
- **Expected Assertions**: Concurrent agreement.

#### Test B3.4: Extreme Disparity (`test_disparity_extreme_divergence`)
- **Input**: Cam 1 = 95.0%, Cam 2 = 10.0% (`\|95.0 - 10.0\| == 85.0%`)
- **Expected Assertions**: Dispute triggered, Camera 1 elevated ground truth upheld.

#### Test B3.5: Inverted Disparity (`test_disparity_inverted_direction`)
- **Input**: Cam 1 = 30.0%, Cam 2 = 50.0% (`\|30.0 - 50.0\| == 20.0% > 15%`)
- **Expected Assertions**: Uses absolute difference; dispute triggered, Camera 1 authoritative.

---

## 5. Tier 3: Cross-Feature Interactions

#### Test C3.1: Date Seek in Cam 2 Gap + Parallax Badging + Slicing (`test_interaction_seek_in_gap_with_slicing`)
- **Flow**: POST `/api/investigate` for `2025-10-14`:
  1. Calendar service identifies date is within Cam 2 gap (Oct 9–24).
  2. Arbiter badges Cam 2 as `FEED_OFFLINE_MISSING` and designates Cam 1 as authoritative ground truth.
  3. Video service slices 165 frames from `video1.mp4` (elevated view).
  4. Response returns valid `video_url`, `camera_used: "Camera 1 (Elevated Mast Ground Truth)"`, and `CAM2_OFFLINE_CAM1_AUTHORITATIVE`.
- **Expected Assertions**: All 4 sub-services interact with 100% cohesion and zero missing fields.

#### Test C3.2: Concurrent Active Date + Foliage Occlusion Adjudication (`test_interaction_concurrent_date_with_occlusion`)
- **Flow**: POST `/api/investigate` for `2025-11-27` (Week 8):
  1. Both cameras active on this date.
  2. Cam 2 exhibits foliage occlusion.
  3. Arbiter triggers `DISPUTE_CAM1_AUTHORITATIVE`.
  4. Video sliced and returned.

#### Test C3.3: Video Slicing 5.5s + Gemini Multimodal Analysis (`test_interaction_video_slicing_with_multimodal_vision`)
- **Flow**:
  1. Video service extracts middle frame (frame 82 or second 33.0) at JPEG quality 95.
  2. Gemini multimodal engine inspects frame for active machinery, tree containment rings, and surface asphalt scraping.
  3. Returns structured `machinery_analysis` mentioning hydraulic excavators, dump trucks, and TREEMOVER.COM boxing.

#### Test C3.4: Milestone Frame URL Resolution via Static Mount (`test_interaction_milestone_frame_static_resolution`)
- **Flow**:
  1. GET `/api/timeline` returns `milestones[0].cam1_frame_url == "/media/frames/cam1_2025-10-14.jpg"` (or similar).
  2. Client issues GET `/media/frames/cam1_2025-10-14.jpg`.
  3. Static file server resolves and serves 1280x720 JPEG frame with status 200 OK.

#### Test C3.5: KPI Ribbon Aggregation vs 52-Week Monotonic Trajectory (`test_interaction_kpi_timeline_consistency`)
- **Flow**:
  1. Compare `overall_clearance_percent` from `/api/kpi` with final milestone clearance in `/api/timeline`.
  2. Verify active gap count in `/api/kpi` matches number of `FEED_OFFLINE_MISSING` sequences in `/api/timeline`.

---

## 6. Tier 4: Real-World Scenarios (Lead RTO Workflows)

#### Test R4.1: Lead RTO Day 1 Operational Briefing (`test_scenario_rto_initial_site_audit`)
- **Scenario**: Lead RTO opens the console on Day 1 to inspect overall site clearance progress and verify telemetry health.
- **Workflow Steps**:
  1. GET `/api/kpi`: Inspect clearance progress, verify 1 active camera gap alert is flagged.
  2. GET `/api/timeline`: Review Week 1–3 milestones, verify Camera 2 is badged `FEED_OFFLINE_MISSING` and Camera 1 is ground truth.
  3. Confirm system status allows RTO to certify initial site status without telemetry false alarms.

#### Test R4.2: Lead RTO On-Demand Forensic Audit for 2025-10-14 (`test_scenario_rto_oct14_forensic_investigation`)
- **Scenario**: Contractor claims surface asphalt scraping was delayed due to heavy rainfall on 2025-10-14. RTO audits that exact shift.
- **Workflow Steps**:
  1. RTO submits POST `/api/investigate` with `{"date": "2025-10-14", "query": "Inspect excavator scraping and soil hauling"}`.
  2. Backend cuts 5.5s shift video representing full 10-hour workday.
  3. Gemini 3.8 Flash analysis verifies CAT 320 excavator was actively scraping asphalt, dump trucks hauled subsoil, and TREEMOVER.COM tree containment was intact.
  4. RTO plays looping video at `/media/clips/investigate_2025-10-14.mp4` to confirm ground truth.

#### Test R4.3: 52-Week Project Clearance Velocity Progression (`test_scenario_clearance_velocity_progression`)
- **Scenario**: Municipal authority audits the 1-year project progress curve from October 2025 to October 2026.
- **Workflow Steps**:
  1. Retrieve all 52 milestones from `/api/timeline`.
  2. Verify clearance trajectory starts low (~5–10% in October 2025) and advances smoothly to >80% by October 2026.
  3. Verify no anomalous regressions occur where clearance drops by >5% without documented rationale.

#### Test R4.4: TREEMOVER.COM Tree Protection Certification (`test_scenario_treemover_containment_certification`)
- **Scenario**: Environmental inspector audits tree protection compliance before foundation excavation.
- **Workflow Steps**:
  1. GET `/api/kpi` confirms `total_trees_boxed` >= 14 (or 128) and certified.
  2. Milestones during October 2025 show active root boxing.
  3. Forensic seek on 2025-10-14 verifies circular root containment rings and TREEMOVER.COM branding are present and intact.

#### Test R4.5: High Concurrency Multi-Date Forensic Seeks (`test_scenario_rapid_consecutive_investigations`)
- **Scenario**: RTO rapidly scrubs and queries 5 dates across different quarters: `2025-10-14`, `2025-11-20`, `2026-02-10`, `2026-06-15`, `2026-10-20`.
- **Workflow Steps**:
  1. Fire 5 consecutive POST `/api/investigate` requests.
  2. Verify all 5 return HTTP 200 OK with distinct valid 5.5s video slices.
  3. Verify memory usage and file descriptors remain clean.

---

## 7. Test Execution & CI/CD Commands

To execute the test suite:

```powershell
# Standard Python unittest runner
python -m unittest backend/tests/test_backend.py

# Verbose test runner
python -m unittest -v backend/tests/test_backend.py
```

### Environmental Prerequisites:
- Python 3.9+ or Python 3.12 (verified: `C:\Users\Rald999\Anaconda3\python.exe` and `C:\Python312\python.exe`)
- `opencv-python` (`cv2` 4.11.0+)
- `fastapi` and `httpx` (for FastAPI `TestClient`)
- `google-adk` and `google-genai`
