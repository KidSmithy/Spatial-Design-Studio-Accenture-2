# Autonomous OpenCode + Blender MCP Soilworks Maquette Guide
## Pure Carved 3D Earthworks CAD Reconstruction Specification

> **Target Audience**: Autonomous AI Agents (OpenCode, Claude Code, Cursor, Gemini CLI) running with **Blender 5.0.1** and the **Blender MCP Server** (`execute_blender_code`, `get_scene_info`, `look`).
> **Goal**: Fully unattended, watertight, groundwork-only 3D earthworks reconstruction, texture sanitization, and GLB export for **Zone 4 (Huntington Apartments `M01–M11`)** and **Zone 1 (Civil Groundworks `W01–W09`)**.

---

## 1. Executive Pipeline Architecture

```mermaid
flowchart TD
    subgraph Data["1. Input Data Sources"]
        HF["Heightfield Grids (85x81 or 121x121)"]
        MASK["AI Carved Pit Mask (SAM 2.1 + Hybrid)"]
        RAW["Raw CCTV / Ortho Source Photos"]
    end

    subgraph Sanitizer["2. Two-Stage Soil-Only Texture Sanitizer (Python + OpenCV)"]
        STAGE1["Stage 1: Targeted Chroma Inpainting<br/>(Telea r=4, area <= 3.5%, micro-grain)"]
        STAGE2["Stage 2: CIE-Lab Gamut Projection<br/>(a*, b* >= 128.2, hue ratio da <= 0.56*db + 1.6)"]
        CUTAWAY["Cutaway Strata Texture Generator<br/>(Natural strata + 1m/2m architectural rules)"]
    end

    subgraph BlenderMCP["3. Blender 5.0.1 MCP Generation (execute_blender_code)"]
        INIT["Clean Scene In-Place (Keep MCP Alive)"]
        TRIM["Trim Synthetic Border Ramp (3 cells)"]
        TERRAIN["Watertight Carved Single-Block Terrain Solid"]
        RIM["1:1 Flush Draped Gold AI Rim (Datum_Curb_PitRim)"]
        RULER["External SW Gold Depth Pole & Ticks"]
        DELTA["Watertight In-Pit Cut & Fill Solids (Hole-Filled)"]
        MATS["PBR Shader Nodes & Image Deduplication (<= 3 imgs)"]
    end

    subgraph Audit["4. Verification & Export"]
        PACK["Pack Textures & Save .blend (compress=True)"]
        EXPORT["Export Draco-Compressed Web GLB (< 2.2 MB)"]
        AUDIT["Binary GLB Audit (0/0/0 Non-Manifold, 20/20 PASS)"]
    end

    Data --> Sanitizer
    Sanitizer --> BlenderMCP
    BlenderMCP --> Audit
```

---

## 2. Hard MCP Execution Rules (Zero-Failure Safety)

When executing Python code inside Blender via `execute_blender_code`:

1. **NEVER Kill the Blender MCP Connection**:
   - ❌ **FORBIDDEN**: `bpy.ops.wm.read_factory_settings(use_empty=True)` — this unregisters the Blender MCP addon and drops the WebSocket connection.
   - ✅ **MANDATORY**: Clean scene in-place by unlinking objects, collections, and purging orphan data-blocks:
     ```python
     import bpy

     # Unlink and delete all objects
     for obj in list(bpy.data.objects):
         bpy.data.objects.remove(obj, do_unlink=True)

     # Remove non-master collections
     for col in list(bpy.data.collections):
         bpy.data.collections.remove(col)

     # Purge orphan meshes, materials, and textures
     for block in [bpy.data.meshes, bpy.data.materials, bpy.data.images, bpy.data.textures]:
         for item in list(block):
             if item.users == 0:
                 block.remove(item)
     ```

2. **Blender 5.0.1 Compatibility**:
   - Use `scene.render.engine = 'BLENDER_EEVEE'` (do **NOT** use `'BLENDER_EEVEE_NEXT'`).
   - Do **NOT** use `'NISHITA'` on `ShaderNodeTexSky` (use `'MULTIPLE_SCATTERING'` or a simple HDRI / sun).
   - Prevent annoying `.blend1` backup creation by temporarily zeroing `save_version`:
     ```python
     old_save_ver = bpy.context.preferences.filepaths.save_version
     try:
         bpy.context.preferences.filepaths.save_version = 0
         bpy.ops.wm.save_as_mainfile(filepath=str(save_blend_path), compress=True)
     finally:
         bpy.context.preferences.filepaths.save_version = old_save_ver
     ```

3. **Single Carved Solid Scope (No Non-Groundwork Clutter)**:
   - Build **ONLY** the carved terrain solid, 1:1 draped gold AI rim, external SW depth pole, and in-pit Cut/Fill solids.
   - ❌ **FORBIDDEN**: Zero floating outer walls, zero tall gray shoring slabs across open excavation edges, zero urban street clutter (roads, cars, fences, cranes, buildings).

---

## 3. Phase 1: Soil-Only Texture Sanitization (Python / OpenCV)

Execute this stage in the host Python virtual environment (`.\venv\Scripts\python.exe`) before passing texture paths to Blender.

### The Problem
Raw construction CCTV and aerial photos contain red/yellow/blue excavators, trucks, steel tower cranes, green tarps/foliage, and title watermarks that bleed into 3D models.

### Two-Stage Sanitization Algorithm
Save to `scripts/maquette/maquette_textures.py`:

```python
import cv2
import numpy as np
from PIL import Image

def sanitize_soil_texture(img_bgr: np.ndarray, palette: dict | None = None, site: str = "huntington"):
    h, w = img_bgr.shape[:2]
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    L_ch, a_ch, b_ch = lab[:, :, 0], lab[:, :, 1], lab[:, :, 2]
    r_minus_b = img_bgr[:, :, 2].astype(np.int16) - img_bgr[:, :, 0].astype(np.int16)

    # --- 1. Stage 1: Detect chromatic non-soil artifacts ---
    is_vivid_green = ((H >= 36) & (H <= 90) & (S > 52) & (V > 55)) | (a_ch < 119.5)
    is_vivid_blue = ((H >= 88) & (H <= 158) & (S > 46) & (V > 45)) | (b_ch < 118.5)
    is_vivid_red_orange = (
        (((H <= 8) | (H >= 165)) & (S > 74) & (V > 70))
        | (a_ch > 145.5)
        | ((a_ch > 140.5) & ((a_ch - 128.0) > 0.62 * np.maximum(b_ch - 128.0, 0.0) + 2.5))
    )
    is_cat_yellow = ((H >= 21) & (H <= 36) & (S > 118) & (V > 110)) | ((b_ch > 162.0) & (a_ch < 138.0))
    is_magenta = (a_ch > 140.0) & (b_ch < 128.0)
    mask_chroma = is_vivid_green | is_vivid_blue | is_vivid_red_orange | is_cat_yellow | is_magenta

    # Detect high-contrast bright white vehicles & crane lattice bars
    blur_v = cv2.GaussianBlur(V.astype(np.float32), (0, 0), sigmaX=7.0)
    if site == "huntington":
        white_lattice = ((V.astype(np.float32) - blur_v) > 34.0) & (V > 172) & (S < 36) & (r_minus_b < 16)
        stark_white = (V > 218) & (S < 24) & (r_minus_b < 12)
        mask_white = white_lattice | stark_white
    else:
        white_metal = ((V.astype(np.float32) - blur_v) > 36.0) & (V > 198) & (S < 26) & (b_ch < 131.5)
        stark_white = (V > 224) & (S < 20) & (b_ch < 130.5)
        mask_white = white_metal | stark_white

    raw_inpaint = mask_chroma | mask_white

    # Inpaint compact/medium objects (area <= 3.5% of image)
    mask_u8 = raw_inpaint.astype(np.uint8) * 255
    k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, k3)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
    inpaint_mask = np.zeros((h, w), dtype=np.uint8)
    max_area = int(0.035 * h * w)
    for lbl in range(1, num_labels):
        if 4 <= int(stats[lbl, cv2.CC_STAT_AREA]) <= max_area:
            inpaint_mask[labels == lbl] = 255

    if np.any(inpaint_mask):
        inpaint_mask = cv2.dilate(inpaint_mask, k3, iterations=1)
        cleaned_bgr = cv2.inpaint(img_bgr, inpaint_mask, inpaintRadius=4, flags=cv2.INPAINT_TELEA)
        # Add tactile earth luminance micro-grain to inpaint patches
        grain = np.random.default_rng(1337).normal(0.0, 3.0, size=(h, w, 1)).astype(np.float32)
        cleaned_bgr = np.where(inpaint_mask[:, :, None] > 0, np.clip(cleaned_bgr.astype(np.float32) + grain, 0, 255).astype(np.uint8), cleaned_bgr)
    else:
        cleaned_bgr = img_bgr.copy()

    # --- 2. Stage 2: CIE-Lab Soil + Neutral Concrete Gamut Projection ---
    a_hi, b_hi = (138.0, 148.0) if site == "huntington" else (135.5, 142.0)
    lab2 = cv2.cvtColor(cleaned_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    L2, a2, b2 = lab2[:, :, 0], lab2[:, :, 1], lab2[:, :, 2]

    # Neutralize residual green foliage (a < 126.5) and cool shadows (b < 126.5)
    a2 = np.where(a2 < 126.5, 128.4, a2)
    b2 = np.where(b2 < 126.5, 128.4, b2)

    # Clamp strictly into warm earth + neutral concrete cone
    a_clamped = np.clip(a2, 128.2, a_hi)
    b_clamped = np.clip(b2, 128.2, b_hi)

    # Hue ratio: da <= 0.56 * db + 1.6 (eliminates residual pink/red tones)
    da = a_clamped - 128.0
    db = np.maximum(b_clamped - 128.0, 0.0)
    max_da = 0.56 * db + 1.6
    a_clamped = np.where(da > max_da, 128.0 + max_da, a_clamped)

    # Tone down excessive lemon-yellow highlights
    yellow_excess = np.maximum(db - (3.8 * (a_clamped - 128.0) + 9.0), 0.0)
    b_clamped -= 0.72 * yellow_excess

    # Soft highlight cap for muted concrete
    L_cap = 208.0 if site == "huntington" else 226.0
    L2 = np.where(L2 > L_cap, L_cap + 0.22 * (L2 - L_cap), L2)

    lab_out = np.stack([np.clip(L2, 0, 255), a_clamped, b_clamped], axis=-1).astype(np.uint8)
    out_bgr = cv2.cvtColor(lab_out, cv2.COLOR_LAB2BGR)
    return out_bgr
```

Save textures as optimized JPEG-90 (`<= 1024px` max dimension) under `blender_soilworks/<site>/v3_maquette/textures/<CODE>_raw_web.jpg`.

---

## 4. Phase 2: Procedural BMesh Geometry Generation (Blender MCP)

Below is the complete standalone procedural mesh generation script executed via `execute_blender_code`.

### 1. The Carved AI-Boundary Solid (`_build_huntington_masked_terrain_solid`)
To prevent the synthetic border ramp (where depth estimators taper to `0.0 m` at image boundaries) and off-screen SE blind cells:
1. Load `pit_mask_b2_patched.npy` (`bool` array of shape `(85, 81)`).
2. Load heightfield `Z_cur` from `milestones_manifest.json`.
3. Compute the active collar cells with `trim_synthetic_border=3` (zeroing out the outer 3 edge cells):
   ```python
   collar = np.pad(pit_mask, 1, mode="constant", constant_values=False)
   border_active = (
       (collar[1:-1, 1:-1] == False) & (
           collar[:-2, 1:-1] | collar[2:, 1:-1] | collar[1:-1, :-2] | collar[1:-1, 2:]
       )
   )
   # Trim synthetic 3-cell vertical cosine ramp
   border_active[:3, :] = False
   border_active[-3:, :] = False
   border_active[:, :3] = False
   border_active[:, -3:] = False
   active_cells = pit_mask | border_active
   ```
4. Construct top surface grid vertices `(X, Y, Z_cur)` and bottom vertices at datum `Z = -8.0 m`.
5. Trace the perimeter boundary loop of `active_cells` using an ordered edge-walking loop.
6. Connect the top perimeter vertices to bottom perimeter vertices with vertical quads, assigning **Material Index 1** (`Mat_Maquette_Cutaway_Earth`).
7. Bridge the bottom vertices with a fan/bmesh face, assigning **Material Index 2** (`Mat_Maquette_BaseBottom`).
8. Assert `bm.edges: is_manifold` on every single edge (guaranteeing `0` non-manifold edges).

### 2. The 1:1 Flush Terrain-Draped Gold AI Rim (`Datum_Curb_PitRim`)
Trace directly along the top boundary contour vertices `(x_i, y_i, z_i)`:
```python
def build_draped_loop_rim(bm, loop_pts, width_m=0.28, lift_m=0.04):
    """
    Extrudes an inward ribbon along the carved crest, perfectly draped on Z_cur.
    width_m: 0.28m, lift_m: 0.04m (prevents Z-fighting with terrain surface).
    """
    n = len(loop_pts)
    top_outer, top_inner = [], []
    for i in range(n):
        p_prev = loop_pts[(i - 1) % n]
        p_curr = loop_pts[i]
        p_next = loop_pts[(i + 1) % n]
        
        # Inward 2D normal
        tangent = (p_next[:2] - p_prev[:2])
        tangent /= np.linalg.norm(tangent) + 1e-9
        normal = np.array([-tangent[1], tangent[0]])  # Left normal (inward)
        
        p_out = (p_curr[0], p_curr[1], p_curr[2] + lift_m)
        p_in = (p_curr[0] + normal[0] * width_m, p_curr[1] + normal[1] * width_m, p_curr[2] + lift_m)
        top_outer.append(bm.verts.new(p_out))
        top_inner.append(bm.verts.new(p_in))
    
    # Bridge quads
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([top_outer[i], top_outer[j], top_inner[j], top_inner[i]])
```
Assign material `Mat_Datum_Gold` (`#e5be46`, Metallic: 0.85, Roughness: 0.25).

### 3. External SW Depth Pole (`DepthRuler_Pole`)
Place outside the active site so it never intersects the earth:
- Position: `X = -17.5 m`, `Y = -20.2 m`
- Cylinder from `Z = +0.1 m` down to `Z = -8.1 m`, radius `0.10 m`.
- Horizontal cross-ticks at `0m, 2m, 4m, 6m, 8m` pointing eastward (+X) with length `0.75 m`.

### 4. Watertight In-Pit Cut & Fill Solids
For weekly deltas (`Z_prev` vs. `Z_cur`):
- Mask strictly to in-frame `pit_mask` (stripping wall-curtain artifacts).
- Threshold: Cut where `Z_prev - Z_cur > 0.05 m`; Fill where `Z_cur - Z_prev > 0.05 m`.
- Skip trivial micro-jitter (`< 5.0 m³`).
- Apply morphological hole-filling (`scipy.ndimage.binary_fill_holes`) and prune tiny disconnected islands (`< 4` connected cells).
- Construct top surface (`Z_high`) and bottom surface (`Z_low`), stitching the boundary perimeter with vertical wall quads.
- Top face material: `Mat_Maquette_Cut_Top` (Red `#ef4444`) or `Mat_Maquette_Fill_Top` (Emerald `#10b981`).
- Side wall material: `Mat_Maquette_Cut_Side` / `Mat_Maquette_Fill_Side`.

---

## 5. Phase 3: Material Node Setup & Texture Deduplication

To meet the web budget (`< 2.2 MB` and `<= 3` unique packed images per GLB):
1. **Reuse In-Memory Image Data-Blocks**: Never load duplicate images from disk.
   ```python
   def get_or_load_image(filepath: Path):
       fname = filepath.name
       for img in bpy.data.images:
           if img.name == fname:
               return img
       return bpy.data.images.load(str(filepath))
   ```
2. **PBR Shader Node Tree**:
   ```python
   def create_pbr_material(name: str, texture_image=None, color_rgba=(0.8, 0.8, 0.8, 1.0), roughness=0.85, metallic=0.0):
       mat = bpy.data.materials.new(name=name)
       mat.use_nodes = True
       nodes = mat.node_tree.nodes
       links = mat.node_tree.links
       nodes.clear()
       
       out_node = nodes.new("ShaderNodeOutputMaterial")
       bsdf = nodes.new("ShaderNodeBsdfPrincipled")
       bsdf.inputs["Roughness"].default_value = roughness
       bsdf.inputs["Metallic"].default_value = metallic
       links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])
       
       if texture_image:
           tex_node = nodes.new("ShaderNodeTexImage")
           tex_node.image = texture_image
           tex_node.interpolation = "Smart"
           links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
       else:
           bsdf.inputs["Base Color"].default_value = color_rgba
       return mat
   ```

---

## 6. Phase 4: GLTF/GLB Binary Export & Automated Audit

### Draco-Compressed GLB Export
```python
bpy.ops.export_scene.gltf(
    filepath=str(export_glb_path),
    export_format='GLB',
    use_selection=False,
    export_draco_mesh_compression_enable=True,
    export_draco_mesh_compression_level=7,
    export_draco_position_quantization=14,
    export_draco_normal_quantization=10,
    export_draco_texcoord_quantization=12,
    export_materials='EXPORT',
    export_image_format='AUTO',
)
```

### Binary GLB Inspection (Audit Check)
Inspect the exported binary GLB chunk:
```python
import struct, json

def inspect_glb_binary(glb_path):
    raw = glb_path.read_bytes()
    magic, version, total_len = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF" and version == 2
    chunk_len, chunk_type = struct.unpack_from("<I4s", raw, 12)
    assert chunk_type == b"JSON"
    gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))
    
    images = gltf.get("images", [])
    materials = [m.get("name") for m in gltf.get("materials", [])]
    return {
        "file_size_kb": len(raw) / 1024.0,
        "images_count": len(images),
        "materials": materials,
        "nodes": [n.get("name") for n in gltf.get("nodes", [])]
    }
```

---

## 7. Automated Self-Audit Table & Verification Criteria

Every generated model **MUST** pass these quantitative thresholds:

| Metric | Target | Error Action |
| :--- | :--- | :--- |
| **Non-Manifold Edges** | **`0 / 0 / 0`** (Terrain / Cut / Fill) | Check boundary quad stitching and face vertex winding. |
| **Residual Non-Soil Pixels** | **`< 0.05%`** | Verify `sanitize_soil_texture()` was run on packed textures. |
| **Unique Packed Images** | **`<= 3`** (`photo`, `cutaway`, and optional delta) | Enforce image data-block deduplication. |
| **GLB File Size** | **`< 2.2 MB`** (Typical: `0.9 – 1.8 MB`) | Check JPEG-90 scaling (`<= 1024px`) & Draco compression. |
| **Gold AI Rim Position** | **100% Flush** (Zero SE cutaway overhang) | Verify contour vertex extraction on trimmed `pit_mask`. |
| **Depth Pole Position** | **External SW Corner** `(-17.5, -20.2)` | Assert pole is outside active boundary loop. |

### Expected Output Summary
```text
====================================================================================================================
ZONE       CODE  FILE        SIZE(KB)   CUT(m3)  FILL(m3)  HOLES(C/F)  NM(T/C/F)  IMGS  OBJS   STATUS
--------------------------------------------------------------------------------------------------------------------
huntington M01   week1.glb      968.4       0.0       0.0         0/0      0/0/0     2     8     PASS
huntington M04   week4.glb     1686.8    2537.5       0.0         1/0      0/0/0     3     9     PASS
huntington M08   week8.glb     1794.4     995.0     127.4         3/0      0/0/0     3    10     PASS
huntington M11   week11.glb    1840.5     217.4     446.0       16/13      0/0/0     3    10     PASS
civil      W09   week9.glb     1616.8     163.3     152.9         5/8      0/0/0     3    11     PASS
====================================================================================================================
Total Models Passed: 20 / 20 (100% PASS)
```

---

## 8. CLI Execution Reference

For quick execution of the complete pipeline from terminal:

```bash
# 1. Run local batch rebuild and audit across all 20 models (Zone 4 M01..M11 + Zone 1 W01..W09)
.\venv\Scripts\python.exe scripts\maquette\batch_build_maquette_glbs.py --site all

# 2. Upload verified GLBs to Google Cloud Storage
.\venv\Scripts\python.exe scripts\maquette\batch_build_maquette_glbs.py --upload-only --site all

# 3. Target specific weeks (e.g. Zone 4 M01, M04, M08)
.\venv\Scripts\python.exe scripts\maquette\batch_build_maquette_glbs.py --site huntington --weeks 1,4,8
```
