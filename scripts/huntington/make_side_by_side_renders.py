import cv2
import numpy as np
from pathlib import Path

root = Path("blender_soilworks/huntington")
renders = root / "renders"
clean_dir = Path("blender_soilworks/huntington_v2_optical/clean_plates")

def make_triple(week_str, title_week):
    clean = cv2.imread(str(clean_dir / f"{week_str}_clean.png"))
    init_bl = cv2.imread(str(renders / f"{week_str}_isometric_cutaway.png"))
    now_bl = cv2.imread(str(renders / f"{week_str}_v3_maquette_textured.png"))
    
    H = 640
    def resize_to_h(img, target_h):
        h, w = img.shape[:2]
        target_w = int(round(w * (target_h / h)))
        return cv2.resize(img, (target_w, target_h), interpolation=cv2.INTER_AREA)

    clean_r = resize_to_h(clean, H)
    init_r = resize_to_h(init_bl, H)
    now_r = resize_to_h(now_bl, H)

    def add_label(img, badge, text, subtext=""):
        banner_h = 75
        canvas = np.zeros((H + banner_h, img.shape[1], 3), dtype=np.uint8)
        canvas[:banner_h, :] = (20, 24, 30)
        canvas[banner_h:, :] = img
        
        cv2.putText(canvas, badge, (20, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 195, 0), 1, cv2.LINE_AA)
        cv2.putText(canvas, text, (20, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2, cv2.LINE_AA)
        if subtext:
            cv2.putText(canvas, subtext, (20, 67), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (160, 175, 190), 1, cv2.LINE_AA)
        
        # Divider on right
        canvas[:, -2:] = (50, 55, 65)
        return canvas

    c_labeled = add_label(clean_r, "SOURCE", f"Real CCTV Video Frame ({title_week})", "Temporal-median unoccluded camera feed")
    i_labeled = add_label(init_r, "BEFORE", "Initial Blender MCP Build", "40x42m box + clutter (trailers, cranes, text)")
    n_labeled = add_label(now_r, "NOW", "Current Blender Build (Maquette)", "13-vertex AI-carved pit + photo strata + 0 clutter")

    combo = np.hstack([c_labeled, i_labeled, n_labeled])
    out_path = renders / f"comparison_{week_str}_side_by_side.png"
    cv2.imwrite(str(out_path), combo)
    print(f"Saved: {out_path} ({combo.shape})")

if __name__ == "__main__":
    make_triple("M04", "M04: Bulk Earthworks")
    make_triple("M08", "M08: Retaining Walls")
    make_triple("M09", "M09: Deep Basement")
