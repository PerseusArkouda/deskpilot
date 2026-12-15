from __future__ import annotations

import json
import re
from typing import Any

from deskpilot_core.models import BBox, ElementSource, UIElement

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_OPEN_RE = re.compile(r"<think>.*?(?=[\[\{])", re.DOTALL | re.IGNORECASE)
_TARS_POINT_RE = re.compile(
    r"(?:start_box|point|coordinate)\s*=?\s*['\"]?\(?\s*([0-9]+(?:\.[0-9]+)?)\s*[,\s]\s*([0-9]+(?:\.[0-9]+)?)\s*\)?['\"]?",
    re.IGNORECASE,
)
_TARS_BOX_RE = re.compile(
    r"<\|box_start\|>\s*\(?\s*([0-9]+(?:\.[0-9]+)?)\s*,\s*([0-9]+(?:\.[0-9]+)?)\s*\)?\s*,\s*\(?\s*([0-9]+(?:\.[0-9]+)?)\s*,\s*([0-9]+(?:\.[0-9]+)?)\s*\)?\s*<\|box_end\|>",
    re.IGNORECASE,
)

_BOX_KEYS = ("bbox_2d", "box_2d", "bbox", "box")
_POINT_KEYS = ("point_2d", "point", "coordinate", "coordinates", "center")


def _strip_think_tags(raw_text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", raw_text)
    if "<think>" in cleaned.lower():
        cleaned = _THINK_OPEN_RE.sub("", cleaned)
    return cleaned.strip()


def _has_coord_fields(obj: dict[str, Any]) -> bool:
    if any(k in obj for k in (*_BOX_KEYS, *_POINT_KEYS)):
        return True
    return isinstance(obj.get("x"), (int, float)) and isinstance(obj.get("y"), (int, float))


def _infer_scale(coords: list[float], img_w: int, img_h: int, coord_mode: str) -> str:
    if coord_mode in ("norm_1000", "norm_1", "pixels"):
        return coord_mode
    if not coords:
        return "pixels"
    max_val = max(coords)
    if max_val <= 1.05:
        return "norm_1"
    if max_val <= 1000.0 and (img_w > 1020 or img_h > 1020 or max_val <= 1000.0):
        # Heuristic: if values look <= 1000 and image is larger than 1000px, treat as 0..1000.
        if max(img_w, img_h) > 1000:
            return "norm_1000"
    return "pixels"


def _to_image_xy(vx: float, vy: float, img_w: int, img_h: int, mode: str) -> tuple[float, float]:
    if mode == "norm_1":
        return vx * img_w, vy * img_h
    if mode == "norm_1000":
        return (vx / 1000.0) * img_w, (vy / 1000.0) * img_h
    return vx, vy


def _to_screen_bbox(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    img_w: int,
    img_h: int,
    origin_x: int,
    origin_y: int,
    scale_x: float,
    scale_y: float,
    coord_mode: str,
) -> BBox:
    ix1, iy1 = _to_image_xy(x1, y1, img_w, img_h, coord_mode)
    ix2, iy2 = _to_image_xy(x2, y2, img_w, img_h, coord_mode)
    lx1, rx2 = min(ix1, ix2), max(ix1, ix2)
    ty1, by2 = min(iy1, iy2), max(iy1, iy2)
    return BBox(
        x=int(round(origin_x + lx1 * scale_x)),
        y=int(round(origin_y + ty1 * scale_y)),
        width=max(8, int(round((rx2 - lx1) * scale_x))),
        height=max(8, int(round((by2 - ty1) * scale_y))),
    )


def _point_to_screen_bbox(
    px: float,
    py: float,
    img_w: int,
    img_h: int,
    origin_x: int,
    origin_y: int,
    scale_x: float,
    scale_y: float,
    coord_mode: str,
    box_size: int = 36,
) -> BBox:
    ix, iy = _to_image_xy(px, py, img_w, img_h, coord_mode)
    sx = int(round(origin_x + ix * scale_x))
    sy = int(round(origin_y + iy * scale_y))
    half = box_size // 2
    return BBox(x=sx - half, y=sy - half, width=box_size, height=box_size)


def _extract_json_candidates(raw_text: str) -> list[Any]:
    candidates: list[str] = []
    for match in _FENCE_RE.finditer(raw_text):
        candidates.append(match.group(1).strip())
    stripped = raw_text.strip()
    candidates.append(stripped)

    # Also slice outermost [...] or {...} if surrounding text exists.
    for opener, closer in (("[", "]"), ("{", "}")):
        start = stripped.find(opener)
        end = stripped.rfind(closer)
        if start != -1 and end > start:
            candidates.append(stripped[start : end + 1])

    parsed: list[Any] = []
    for text in candidates:
        if not text:
            continue
        try:
            parsed.append(json.loads(text))
        except Exception:
            continue
    return parsed


def _flatten_items(obj: Any) -> list[dict[str, Any]]:
    if isinstance(obj, list):
        return [item for item in obj if isinstance(item, dict)]
    if isinstance(obj, dict):
        if isinstance(obj.get("elements"), list):
            return [item for item in obj["elements"] if isinstance(item, dict)]
        if _has_coord_fields(obj):
            return [obj]
        if isinstance(obj.get("arguments"), dict):
            return [obj["arguments"]]
    return []


def _extract_partial_json_objects(raw_text: str) -> list[dict[str, Any]]:
    """Recover complete {...} element objects even if a JSON array was truncated by max_tokens."""
    recovered: list[dict[str, Any]] = []
    depth = 0
    start = -1
    in_str = False
    escaped = False

    for i, ch in enumerate(raw_text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_str:
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start != -1:
                snippet = raw_text[start : i + 1]
                try:
                    obj = json.loads(snippet)
                    if isinstance(obj, dict) and _has_coord_fields(obj):
                        recovered.append(obj)
                except Exception:
                    pass
                start = -1
    return recovered


def parse_vlm_elements(
    raw_text: str,
    img_w: int,
    img_h: int,
    origin_x: int = 0,
    origin_y: int = 0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    coordinate_mode: str = "auto",
    default_name: str = "VLM Target",
) -> list[UIElement]:
    """Parse VLM grounding outputs across Qwen3-VL, Fara-7B, UI-TARS, and generic JSON formats."""
    cleaned_text = _strip_think_tags(raw_text)
    results: list[UIElement] = []

    # 1. Try full JSON extraction first, then partial object recovery on truncated output.
    items: list[dict[str, Any]] = []
    for cand in _extract_json_candidates(cleaned_text):
        items = _flatten_items(cand)
        if items:
            break
    if not items:
        items = _extract_partial_json_objects(cleaned_text)

    if items:
        all_nums: list[float] = []
        for item in items:
            for key in (*_BOX_KEYS, *_POINT_KEYS):
                val = item.get(key)
                if isinstance(val, (list, tuple)):
                    for n in val:
                        if isinstance(n, (int, float)):
                            all_nums.append(float(n))
            for coord_key in ("x", "y"):
                val = item.get(coord_key)
                if isinstance(val, (int, float)):
                    all_nums.append(float(val))
        mode = _infer_scale(all_nums, img_w, img_h, coordinate_mode)

        for idx, item in enumerate(items, start=1):
            role = str(item.get("role") or item.get("type") or "Element")
            name = str(item.get("name") or item.get("label") or item.get("text") or default_name)
            conf = float(item.get("confidence", 0.88))

            box_val = next((item.get(k) for k in _BOX_KEYS if item.get(k) is not None), None)
            pt_val = next((item.get(k) for k in _POINT_KEYS if item.get(k) is not None), None)

            bbox: BBox | None = None
            if isinstance(box_val, (list, tuple)) and len(box_val) == 4:
                x1, y1, x2, y2 = [float(v) for v in box_val]
                bbox = _to_screen_bbox(
                    x1, y1, x2, y2, img_w, img_h, origin_x, origin_y, scale_x, scale_y, mode
                )
            elif isinstance(pt_val, (list, tuple)) and len(pt_val) >= 2:
                px, py = float(pt_val[0]), float(pt_val[1])
                bbox = _point_to_screen_bbox(
                    px, py, img_w, img_h, origin_x, origin_y, scale_x, scale_y, mode
                )
            elif isinstance(item.get("x"), (int, float)) and isinstance(item.get("y"), (int, float)):
                px, py = float(item["x"]), float(item["y"])
                bbox = _point_to_screen_bbox(
                    px, py, img_w, img_h, origin_x, origin_y, scale_x, scale_y, mode
                )

            if bbox is not None:
                results.append(
                    UIElement(
                        id=f"v{idx}",
                        role=role[:40],
                        name=name[:120],
                        bbox=bbox,
                        source=ElementSource.VLM,
                        confidence=max(0.0, min(1.0, conf)),
                    )
                )
        if results:
            return results

    # 2. Try UI-TARS box tag syntax: <|box_start|>(x1,y1),(x2,y2)<|box_end|>
    for idx, m in enumerate(_TARS_BOX_RE.finditer(cleaned_text), start=1):
        nums = [float(m.group(i)) for i in range(1, 5)]
        mode = _infer_scale(nums, img_w, img_h, coordinate_mode)
        bbox = _to_screen_bbox(
            nums[0], nums[1], nums[2], nums[3], img_w, img_h, origin_x, origin_y, scale_x, scale_y, mode
        )
        results.append(
            UIElement(
                id=f"v{idx}",
                role="Element",
                name=default_name,
                bbox=bbox,
                source=ElementSource.VLM,
                confidence=0.85,
            )
        )
    if results:
        return results

    # 3. Try UI-TARS / point regex: click(start_box='(450,320)')
    for idx, m in enumerate(_TARS_POINT_RE.finditer(cleaned_text), start=1):
        px, py = float(m.group(1)), float(m.group(2))
        mode = _infer_scale([px, py], img_w, img_h, coordinate_mode)
        bbox = _point_to_screen_bbox(
            px, py, img_w, img_h, origin_x, origin_y, scale_x, scale_y, mode
        )
        results.append(
            UIElement(
                id=f"v{idx}",
                role="Element",
                name=default_name,
                bbox=bbox,
                source=ElementSource.VLM,
                confidence=0.85,
            )
        )

    return results
