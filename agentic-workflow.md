# Agentic Workflow Architecture (Video-Native Upgraded Across All 3 Sites)

All **6 Google ADK agents** across **3 orchestration flows** and **3 project sites** (Civil Clearance & Earthworks, Spidle Hall Demolition, and Cambridge Hall Demolition). Highlights the multimodal distinction between **still image measurement** and **direct MP4 video motion analysis**.

---

## All Flows Overview

```mermaid
flowchart TD
    subgraph F1["1 - TIMELINE BUILD (Image-Based)"]
        direction TB
        T1["CLI or POST /api/rebuild"]
        T2["FootageService"]
        T3["TimestampReader Agent - Image"]
        T4["FrameMeasurer Agent x N - Image"]
        T5{"Cameras disagree?"}
        T6["FrameMeasurer Discussion - Image"]
        T7["DisputeArbiter Agent - Text"]
        T8["WeekRecord JSON"]
        T1 --> T2 --> T3 --> T4 --> T5
        T5 -- Yes --> T6 --> T7
        T5 -- No --> T7
        T7 --> T8
    end

    subgraph F2["2 - LIVE INVESTIGATION (Multi-Zone Video-Native + Image)"]
        direction TB
        I1["POST /api/investigate {date, query, zone}"]
        I_ZONE{"Target Zone?"}
        I1 --> I_ZONE

        subgraph F2_CIVIL["Civil Site (Dual Camera)"]
            direction TB
            IC_CLIP["OpenCV: slice 5.5s MP4 clip + keyframe"]
            IC_VISION["ForensicVisionAnalyst Agent\nNative 5.5s MP4 (video/mp4)"]
            IC_MEASURE["FrameMeasurer Agent x 2 cameras\nBaseline + Month + Week + Current"]
            IC_ARB["DisputeArbiter Agent\nReconcile dual-camera parallax"]
            IC_CLIP --> IC_VISION & IC_MEASURE
            IC_VISION & IC_MEASURE --> IC_ARB
        end

        subgraph F2_ZONES["Spidle / Cambridge (Single Camera Demolition)"]
            direction TB
            IZ_CLIP["zone_service: slice 2.5s MP4 clip + keyframe"]
            IZ_VISION["Gemini Video Multimodal\nNative 2.5s MP4 (video/mp4)"]
            IZ_MEASURE["Baseline vs Milestone teardown %"]
            IZ_CLIP --> IZ_VISION & IZ_MEASURE
        end

        I_ZONE -- "civil" --> IC_CLIP
        I_ZONE -- "spidle / cambridge" --> IZ_CLIP

        I_RESP["InvestigateResponse JSON\n(Embedded MP4 player + motion findings + clearance)"]
        IC_ARB --> I_RESP
        IZ_VISION & IZ_MEASURE --> I_RESP
    end

    subgraph F3["3 - CHAT and INSIGHTS (Text-Only)"]
        direction TB
        C1["GET /api/insights/narrative"]
        C2["InsightsService - stats from stored data"]
        C3["InsightsAnalyst Agent - Text"]
        C4["Cached narrative"]
        C5["POST /api/chat"]
        C6["SiteAssistant Agent - 5 tools"]
        C7["Reply + attachments"]
        C1 --> C2 --> C3 --> C4
        C5 --> C6 --> C7
    end

    GEMINI["Gemini API"]
    T3 -.-> GEMINI
    T4 -.-> GEMINI
    T6 -.-> GEMINI
    T7 -.-> GEMINI
    I3 -.->|"Native video/mp4"| GEMINI
    I4 -.-> GEMINI
    I5 -.-> GEMINI
    C3 -.-> GEMINI
    C6 -.-> GEMINI
```

---

## 1 - Timeline Build (Still-Image Pipeline)

Source: [build_timeline.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/build_timeline.py), [progress_service.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/services/progress_service.py), [agent_service.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/services/agent_service.py)

*Measures cumulative site clearance against historical reference frames. Ground clearance changes cumulatively over weeks, so static high-resolution keyframes are used.*

```mermaid
flowchart TD
    START["CLI: build_timeline or POST /api/rebuild"]
    START --> THROTTLE["Init Throttle - min interval between calls"]
    THROTTLE --> SPANS["FootageService.spans - read first/last timestamp per camera"]
    SPANS --> DATES["Generate weekly milestone dates from footage range"]
    DATES --> MANIFEST["Create or validate TimelineManifest"]

    MANIFEST --> LOOP["For each week"]
    LOOP --> SKIP_CHK{"Already built?"}
    SKIP_CHK -- Yes --> LOOP
    SKIP_CHK -- No --> LOCATE["locate_all - binary search for frame nearest ref time"]

    LOCATE --> TS["AGENT: TimestampReader - read burned-in date-time (JPEG)"]
    TS --> TS_ERR{"Rate limited?"}
    TS_ERR -- Yes --> TS_RETRY["Exponential backoff + jitter, max attempts"]
    TS_RETRY --> TS
    TS_ERR -- No --> TS_OK["Verify: parses, not backwards, confirm 2nd read"]
    TS_OK --> SAVE_KF["Save keyframe JPEG at 1280x720"]

    SAVE_KF --> CAM_LOOP["For each camera with footage"]
    CAM_LOOP --> REFS["select_references"]
    REFS --> REFS_NOTE["Finds: baseline, prev week, prev month, last share, anchor pct"]
    REFS_NOTE --> BASE_CHK{"Has baseline?"}
    BASE_CHK -- No --> ANCHOR["Calc anchor from other cameras or stored figure"]
    BASE_CHK -- Yes --> FM
    ANCHOR --> FM

    FM["AGENT: FrameMeasurer"]
    FM --> FM_NOTE["Input: BASELINE + PREV WEEK + PREV MONTH + CURRENT (JPEGs)"]
    FM_NOTE --> FM_OUT["Output: share cleared pct, scraped pct, trees, occlusion, evidence"]

    FM_OUT --> FM_ERR{"Rate limited?"}
    FM_ERR -- Yes --> FM_RETRY["Backoff + jitter"]
    FM_RETRY --> FM
    FM_ERR -- No --> FM_SCHEMA{"Schema valid?"}
    FM_SCHEMA -- No, 1st try --> FM
    FM_SCHEMA -- Yes --> CALC["clearance = anchor + remaining x share / 100"]

    CALC --> DROP_CHK{"Share fell below last reading without reason?"}
    DROP_CHK -- Yes --> DROP_ASK["AGENT: FrameMeasurer re-ask - look again, was X now Y"]
    DROP_ASK --> DROP2{"Still no reason?"}
    DROP2 -- Yes --> DROP_FORCE["Force progress_dropped = true"]
    DROP2 -- No --> READING["CameraReading recorded"]
    DROP_FORCE --> READING
    DROP_CHK -- No --> READING

    READING --> MORE_CAM{"More cameras?"}
    MORE_CAM -- Yes --> CAM_LOOP
    MORE_CAM -- No --> DISPARITY

    DISPARITY{"2+ usable cameras AND spread above threshold?"}
    DISPARITY -- Yes --> DISCUSS["AGENT: FrameMeasurer x N - discussion round"]
    DISCUSS --> DISCUSS_NOTE["Each camera re-checks once given the others evidence"]
    DISPARITY -- No --> VERDICT

    DISCUSS_NOTE --> VERDICT["Verdict in code"]
    VERDICT --> V_RULES["1 camera = SINGLE SOURCE, spread above threshold = DISPUTE, else = AGREEMENT"]
    V_RULES --> ARBITER["AGENT: DisputeArbiter - write 2-3 sentence reasoning"]
    ARBITER --> ARB_NOTE["Cannot change verdict or invent numbers"]
    ARB_NOTE --> SAVE["Save WeekRecord to timeline/week_NN.json"]
    SAVE --> LOOP
```

---

## 2 - Live Investigation (Multi-Zone Video-Native Flow)

Source: [investigate.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/routers/investigate.py) & [zone_service.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/services/zone_service.py)

*Dynamic motion analysis ingests the native H.264 MP4 video file directly to detect equipment activity, hauling transit, and worker tasks, while keyframe photos are measured against historical baseline anchors.*

```mermaid
flowchart TD
    REQ["POST /api/investigate {date, query, zone}"]
    REQ --> PARSE["calendar_service.parse_date()"]
    PARSE --> ZONE_CHK{"Target Zone?"}

    subgraph CIVIL["Civil Clearance (Dual Fixed Cameras)"]
        direction TB
        C_LOC["footage_service.locate_all(day)"]
        C_PAR["For each camera in parallel"]
        C_CLIP["video_service.slice_clip:\ncut 5.5s MP4 + extract keyframe"]
        C_VISION["AGENT: ForensicVisionAnalyst\nNative 5.5s MP4 (video/mp4)"]
        C_MEASURE["measure_cameras: FrameMeasurer x 2\n(Baseline + Month + Week + Current JPEGs)"]
        C_ADJ["agent_service.adjudicate:\nreconcile dual-camera spread\n+ DisputeArbiter reasoning"]

        C_LOC --> C_PAR --> C_CLIP
        C_CLIP -->|"5.5s MP4"| C_VISION
        C_CLIP -->|"JPEG Frame"| C_MEASURE
        C_VISION & C_MEASURE --> C_ADJ
    end

    subgraph DEMO["Spidle / Cambridge (Single Camera Demolition)"]
        direction TB
        Z_DATE["zone_service.date_to_second:\ncalibrate date to video timestamp"]
        Z_CLIP["zone_service.slice_clip:\ncut 2.5s MP4 + extract keyframe"]
        Z_VISION["Gemini Video Understanding:\nNative 2.5s MP4 (video/mp4)"]
        Z_MEASURE["Single-camera structural teardown % vs Day 1 baseline"]
        Z_ARB["Arbitration:\nVERDICT_SINGLE_SOURCE"]

        Z_DATE --> Z_CLIP
        Z_CLIP -->|"2.5s MP4"| Z_VISION
        Z_CLIP -->|"JPEG Frame"| Z_MEASURE
        Z_VISION & Z_MEASURE --> Z_ARB
    end

    ZONE_CHK -- "civil" --> C_LOC
    ZONE_CHK -- "spidle | cambridge" --> Z_DATE

    C_ADJ --> RESP["InvestigateResponse JSON:\n• verdict, arbiter_reasoning\n• clearance_percent (mean/min/max/spread)\n• cameras[] with embedded MP4 video player,\n  dynamic machinery analysis, and keyframes"]
    Z_ARB --> RESP
```

---

## 3 - Chat and Insights (Text-Only)

Source: [adk_assistant.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/agents/adk_assistant.py), [insights_service.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/services/insights_service.py)

### Insights Narrative

```mermaid
flowchart TD
    N1["GET /api/insights/narrative - start, end, compare"]
    N1 --> N2["InsightsService.build - stats events milestones from stored data, no model"]
    N2 --> N3["facts_for_narrative - structured text of all facts"]
    N3 --> N4{"Cached narrative for these exact facts?"}
    N4 -- Yes --> N5["Return cached InsightsNarrative"]
    N4 -- No --> N6["AGENT: InsightsAnalyst"]
    N6 --> N6B["Write briefing from facts only, quote exactly, never invent"]
    N6B --> N7["Output: summary, highlights, caveats, recommendation"]
    N7 --> N8["Cache in Supabase (insight_narratives) keyed by hash"]
```

### Chat Assistant

```mermaid
flowchart TD
    C1["POST /api/chat - session_id + message"]
    C1 --> C2["Get or create InMemorySession - multi-turn kept"]
    C2 --> C3["AGENT: SiteAssistant - tool-calling agent"]
    C3 --> C3B["Rules: must call tool first, never sees video, marks guesses"]

    C3B --> C4["ADK auto-selects tools"]
    C4 --> T1["get_project_overview - latest KPIs"]
    C4 --> T2["get_period_summary - stats milestones events for date range"]
    C4 --> T3["get_milestone_details - full detail of one week"]
    C4 --> T4["list_events - filter by type and date range, max 30"]
    C4 --> T5["show_evidence - frame or clip shown under reply"]

    T1 --> REPLY["Model synthesises reply from tool results + history"]
    T2 --> REPLY
    T3 --> REPLY
    T4 --> REPLY
    T5 --> REPLY
    REPLY --> OUT["Response: reply text + ChatAttachments"]
```

---

## Agent Registry & Input Modalities

| Agent Name | Modality In | Modality Out | What it does | Used In |
|---|---|---|---|---|
| **TimestampReader** | Still Image (JPEG) | Structured JSON (`FrameTimestamp`) | Reads the burned-in timestamp string & strptime format | Timeline Build |
| **SiteTypeClassifier** | 3 Still Images (Start, Midpoint, End) | Structured JSON (`SiteTypeClassification`) | Once per site build: decides `site_demolition` vs `ground_works` (`unclear` fails the build); stored on the manifest | Timeline Build (all 4 sites) |
| **GroundWorksMeasurer** (was FrameMeasurer) | Still Images (Baseline, Month, Week, Current) | Structured JSON (`ProgressRead`) | Measures cumulative % cleared/excavated, scraped %, trees, occlusions for `ground_works` sites | Timeline Build, Investigation |
| **DemolitionMeasurer** | Still Images (Baseline, Month, Week, Current) | Structured JSON (`ProgressRead`) | Measures cumulative % of structure demolished for `site_demolition` sites | Timeline Build |
| **ForensicVisionAnalyst** | **Video Clip (5.5s MP4)** | Structured JSON (`MachineryAnalysis`) | Analyzes dynamic temporal motion: active vs idle gear, worker operations, hauling | Investigation only |
| **DisputeArbiter** | Text Prompt | Structured JSON (`ArbiterReport`) | Writes 2-3 sentence verdict justification | Timeline Build, Investigation |
| **SoilworksSurveyorAgent** | GCS DEMs + `0.016 px` Camera + Wall-Toe ROIs | Pure-NumPy DEM Cut/Fill `m3` + 2D Heatmap PNGs | Flow 1 cloud-native surveyor (6 tools: `get_depth_model_leaderboard`, `inspect_retaining_wall_roi`, `raycast_wall_toe_points`, `run_dem_differencing`, `audit_physical_sanity`, `publish_volumetrics_to_cloud`) | Offline Volumetric Build (`scripts/run_adk_soilworks_pipeline.py`) |
| **VolumetricAssistant** | Text Prompt + Supabase Tools | Answer + GCS Heatmap Attachments | Flow 3 read-only volumetric assistant (3 tools: `get_volumetric_breakdown`, `compare_volumetric_progress`, `show_volumetric_evidence`) | Live API (`POST /api/volumetrics/chat`) |

---

## Pure-Python Optical DEM Volumetrics (Zero Blender, 100% Supabase + GCS)

Source: [volumetric_service.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/services/volumetric_service.py), [adk_soilworks.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/agents/adk_soilworks.py), [volumetrics.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/backend/routers/volumetrics.py)

- **Flow 1 (`SoilworksSurveyorAgent`)**: Pulls `MoGe-2` & `Depth Pro` anchored heightfields, `calibrated_camera.json`, and `gemini_wall_toe_anchors.json` strictly from GCS, computes bilinear quad-prism Cut/Fill $\text{m}^3$ + `[Low..High]` (`±%`) confidence bands, renders 11 3-panel 2D DEM Cut/Fill Heatmap PNGs, uploads heatmaps to GCS (`frames/huntington/milestone_XX_dem_diff.png`), and upserts `volumetrics_run:{zone}` + `volumetrics_milestone:{zone}:{mm}` into Supabase `insight_narratives` (zero local fallbacks).
- **Flow 3 (`GET /api/volumetrics` & `POST /api/volumetrics/chat`)**: Serves stored Supabase metrics + GCS `/media/...` heatmaps to `SoilStrataViewer.jsx`, `InsightsAnalyst` (`facts_for_narrative`), Telegram RTO Q&A (`backend/telegram_bot/qa.py`), and `VolumetricAssistant`.
| **InsightsAnalyst** | Structured Text Facts | Structured JSON (`InsightsNarrative`) | Compiles weekly or monthly site manager briefings | Insights Narrative |
| **SiteAssistant** | Text Prompt + Tool Outputs | Conversational Text + Attachments | Answers user questions by executing 5 retrieval tools | Interactive Chat |
