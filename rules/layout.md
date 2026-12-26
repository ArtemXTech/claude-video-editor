# Camera and screen

`settings.json` holds the layouts:

- `side`: the camera at the left, the screen at the right. Both have round corners and a soft shadow.
- `phone`: only the recording, in the middle of the background. For a recording from a phone, and for a video without a camera.
- `corner`: the screen fills the picture, with a small square camera on it.
- `camera`: the camera fills the picture.
- `screen`: the screen fills the picture, no camera.

`screen` and `camera` in a layout are boxes: [left, top, width, height] in a 1920 x 1080 picture. `corner` and `camera` use zoom, pan and tilt instead. Pan and tilt count in pixels from the middle; a positive tilt is up. `"frame": true` gives round corners, `radius` says how round.

- Stay in the default layout unless there is a reason not to. The face stays visible.
- Use `camera` for the opening promise, a warning, a personal story and the close.
- Use `screen` only while the viewer has to read something the camera would cover, and only for as long as that takes.
- Change the layout where a new thought starts, not in the middle of a sentence.
- Do not switch fast. A layout stays for at least 5 seconds.
- Inside one recording the camera and the screen glide to their new places in half a second (`change_seconds`; 0 turns it off). A jump to another recording is a plain cut.
- The face is not in the middle of the camera? Change `camera_center`: 0 is the left edge of the camera picture, 1 the right edge.
