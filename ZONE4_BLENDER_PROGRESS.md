# Zone 4 (Huntington `M01–M11`) — Blender Build Progress

```mermaid
flowchart LR
    V["1. CCTV Timelapse Video<br/>(Clean Photos + Site Scale)"] --> D["2. AI Depth<br/>MoGe-2 + Depth Pro +<br/>Gemini Vision"]
    D --> HF["3. 3D Ground<br/>Height Map"]

    HF --> COL["4a. Map Video Colors<br/>+ Soil-Only Cleanup<br/>(Remove Vehicles/Cranes)"]
    HF --> MASK["4b. AI Pit Outline<br/>SAM 2.1<br/>(Carved Boundary)"]

    COL --> BLD["5. Blender 3D Models<br/>(Carved Pit, Gold Rim,<br/>Depth Ruler, Cut/Fill)"]
    MASK --> BLD

    BLD --> GCS["6. Cloud Storage<br/>(11 Live Web GLBs)"]
```
