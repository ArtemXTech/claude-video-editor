"""Where the screen and the camera sit in the picture. The preview, Resolve and the drawings all ask here."""
from __future__ import annotations


def fit(size, area) -> list[float]:
    """The largest box with the shape of `size` in the middle of `area`."""
    k = min(area[2] / size[0], area[3] / size[1])
    w, h = size[0] * k, size[1] * k
    return [area[0] + (area[2] - w) / 2, area[1] + (area[3] - h) / 2, w, h]


def boxes(layout: dict, active, width: int, height: int) -> dict:
    """{"screen": box, "camera": box or None}. A box is [left, top, width, height] in pixels of the picture."""
    k = width / 1920
    screen = fit(active[2:], [v * k for v in layout["screen"]]) if "screen" in layout else [0, 0, width, height]
    if layout.get("hidden"):
        return {"screen": screen, "camera": None}
    if "camera" in layout:
        return {"screen": screen, "camera": [v * k for v in layout["camera"]]}
    w, h = (height if layout.get("square") else width) * layout["zoom"], height * layout["zoom"]
    return {"screen": screen, "camera": [width / 2 + layout["pan"] * k - w / 2, height / 2 - layout["tilt"] * k - h / 2, w, h]}


def view(box, source, center: float = 0.5) -> list[float]:
    """The part of `source` that fills `box`: [left, top, width, height]. What does not fit is cut off."""
    zoom = max(box[2] / source[2], box[3] / source[3])
    w, h = box[2] / zoom, box[3] / zoom
    left = min(max(source[0] + source[2] * center - w / 2, source[0]), source[0] + source[2] - w)
    return [left, source[1] + (source[3] - h) / 2, w, h]


def resolve_values(box, source, width: int, height: int, center: float = 0.5) -> dict:
    """The same place as Resolve writes it. Crop counts before the zoom, pan and tilt after it."""
    left, top, w, h = view(box, source, center)
    zoom = box[2] / w
    return {"ZoomX": zoom, "ZoomY": zoom,
            "Pan": box[0] + box[2] / 2 - width / 2 - zoom * (left + w / 2 - width / 2),
            "Tilt": height / 2 - box[1] - box[3] / 2 + zoom * (top + h / 2 - height / 2),
            "CropLeft": left, "CropRight": width - left - w, "CropTop": top, "CropBottom": height - top - h}
