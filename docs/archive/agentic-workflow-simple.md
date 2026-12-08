# How the AI Tracks Construction Progress (Simple Guide)

> **Superseded.** This document describes an earlier design of the project and no longer matches the code. It is kept for history only. For the current design see [docs/architecture.md](../architecture.md).

This platform watches civil construction and demolition across **3 sites** (Civil Clearance & Earthworks, Spidle Hall Demolition, and Cambridge Hall Demolition).

It uses **AI agents** in two distinct ways:
1. **Photo Snapshots** for measuring long-term land and building clearance (comparing Day 1 starting photo vs. today's photo).
2. **Moving Video Clips** for daily investigations across all 3 sites (watching moving video clips to see which excavators, dump trucks, and demolition rigs are actively working).

---

## The Big Picture

```mermaid
flowchart TD
    subgraph INPUT["The Raw Footage"]
        V1["Camera 1: Continuous Time-lapse"]
        V2["Camera 2: Continuous Time-lapse"]
    end

    subgraph ENGINE["Parallel AI Inspection Engine"]
        subgraph CAM1["Camera 1 Inspection"]
            direction TB
            C1_EXT["OpenCV: Extract Keyframe & Clip"]
            C1_CV["Spatial CV Analysis: FrameMeasurer\nMeasures % ground cleared vs baseline"]
            C1_VIDEO["Motion Analysis: ForensicVisionAnalyst\nWatches clip for active machinery"]
            C1_EXT --> C1_CV
            C1_EXT --> C1_VIDEO
        end

        subgraph CAM2["Camera 2 Inspection"]
            direction TB
            C2_EXT["OpenCV: Extract Keyframe & Clip"]
            C2_CV["Spatial CV Analysis: FrameMeasurer\nMeasures % ground cleared vs baseline"]
            C2_VIDEO["Motion Analysis: ForensicVisionAnalyst\nWatches clip for active machinery"]
            C2_EXT --> C2_CV
            C2_EXT --> C2_VIDEO
        end

        ARBITER["Dispute Arbiter AI\n:\n• Reconciles parallax and visual spread\n• Detects tree canopy occlusion\n• Adjudicates single ground truth"]
    end

    subgraph OUTPUT["What the User Sees"]
        DASH["Executive Dashboard & KPIs"]
        TIMELINE["52-Week Progress Timeline"]
        PLAYER["Daily Video Player & Motion Report"]
        CHAT["AI Chatbot that answers questions"]
    end

    V1 --> C1_EXT
    V2 --> C2_EXT
    C1_CV --> ARBITER
    C2_CV --> ARBITER
    ARBITER --> DASH
    ARBITER --> TIMELINE
    ARBITER --> PLAYER
    ARBITER --> CHAT
```

---

## When Does the AI Use Photos vs. Video?

| Task | What the AI Looks At | Why? |
|---|---|---|
| **Weekly Clearance %** | **Still Photos (Snapshots)**<br>• Baseline (Day 1 photo)<br>• Prior month & week snapshots<br>• Today's photo | Land clearance and structural demolition take weeks. Comparing sharp photo snapshots shows exactly what was cleared or demolished, without processing millions of redundant video frames. |
| **Reading the Clock** | **Still Photo (1 snapshot)** | Reading the burned-in date/time overlay at noon on the Civil site only requires one clear photo. |
| **Daily Investigation** | **Moving Video Clips**<br>(5.5s for Civil, 2.5s for Spidle/Cambridge) | You cannot tell if an excavator is running or turned off from a still photo. The AI watches moving video to observe excavator arms moving, exhaust smoke, dump trucks driving, and worker operations. |
| **Weekly Briefing & Chat** | **Text & Stored Numbers** | The briefing writer and chatbot read the stored timeline numbers and summaries to answer questions in plain English. |

---

## The 3 Workflows in Plain English

```mermaid
flowchart TD
    subgraph JOB1["1. Building the Weekly Timeline (Still Photos)"]
        B1["Pick each Wednesday at 12:00 noon"]
        B2["Find the matching photo frame from each camera"]
        B3["AI reads the date stamp on the photo"]
        B4["AI compares today's photo against Day 1 baseline"]
        B5["AI measures % cleared & trees boxed"]
        B6{"Do cameras agree?"}
        B7["Discussion: each AI double-checks the other's photo"]
        B8["AI writes explanation for the week"]
        B9["Save to database / JSON"]

        B1 --> B2 --> B3 --> B4 --> B5 --> B6
        B6 -- "Dispute (>15% difference)" --> B7 --> B8
        B6 -- "Agreement" --> B8
        B8 --> B9
    end

    subgraph JOB2["2. Investigating Any Date (Moving Video + Keyframe CV)"]
        I1["User chooses any date & site (Civil, Spidle, or Cambridge)"]
        I2["Backend cuts a short video clip (5.5s Civil, 2.5s Demolition)"]
        I3["Temporal Motion AI watches clip: active vs idle gear, workers, hauling"]
        I4["Spatial CV Analysis checks keyframe to verify clearance %"]
        I5["AI Arbiter writes the final daily summary"]
        I6["Frontend plays the video alongside the motion report"]

        I1 --> I2 --> I3 --> I5
        I2 --> I4 --> I5
        I5 --> I6
    end

    subgraph JOB3["3. Chat & Written Briefings (Text Only)"]
        C1["User asks a question or selects a monthly date range"]
        C2["AI reads the stored weekly milestone records"]
        C3["AI writes an executive briefing or answers the question"]
        C4["Attaches relevant photos or video clips if requested"]

        C1 --> C2 --> C3 --> C4
    end
```

---

## The 6 AI Specialists

Think of the system as a team of 6 specialist engineers:

1. **The Clock Reader (`TimestampReader`)** — Looks at a photo and reads the camera's burned-in digital clock.
2. **The Land Surveyor (`FrameMeasurer`)** — Compares the starting photo with today's photo and calculates the percentage of vegetation cleared.
3. **The Motion Detective (`ForensicVisionAnalyst`)** — Watches the 5.5-second video clip to catch moving vehicles, swinging excavator buckets, and worker activities.
4. **The Chief Arbiter (`DisputeArbiter`)** — Compares Camera 1 and Camera 2; if foliage blocks one camera, it explains why Camera 1 is trusted.
5. **The Report Writer (`InsightsAnalyst`)** — Takes all the month's numbers and writes an executive briefing for the site manager.
6. **The Site Assistant (`SiteAssistant`)** — A chatbot with access to the project database that answers questions like *"Which weeks had camera disputes?"* or *"Show me the video from March 2nd."*
