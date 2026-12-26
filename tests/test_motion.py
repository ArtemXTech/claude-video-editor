"""Mouse, zooms, covers, round corners, layout changes, and how the preview puts them together."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from editor import cover, cursor, frame, motion, preview, timeline, zoom
from editor.project import EditError, settings, write_json
from editor.resolve import build

CONF = settings()
LOOK, LAYOUTS = CONF["motion"], CONF["layouts"]
FPS, WHOLE, TALL = 30, [0, 0, 1920, 1080], [96, 0, 1728, 1080]


def take(frames=600, active=WHOLE, start=0, **more):
    return {"name": "main", "extra": False, "start": start, "frames": frames, "active": active, "cursor": None, **more}


def clip(source, record, frames, layout="side", number=0):
    return {"source": source, "record": record, "frames": frames, "layout": layout, "take": number}


def moves(*places):
    return [{"t": t, "x": x, "y": y} for t, x, y in places]


def track(places, clicks=(), frames=600):
    return cursor.Track({"moves": moves(*places), "clicks": [{"t": t, "x": x, "y": y} for t, x, y in clicks]}, frames, FPS, LOOK["cursor_smooth"])


def scene(clips, tracks=(None,), takes=None, **project):
    return motion.Scene({"fps": FPS, "width": 1920, "height": 1080, **project}, clips, takes or [take()], list(tracks), LOOK)


class ReadMouse(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def save(self, name, data):
        write_json(self.folder / name, data)
        return self.folder / name

    def test_the_own_format_and_a_late_start(self):
        file = self.save("mouse.json", {"moves": moves((0.0, 0.1, 0.2), (1, 0.3, 0.4)), "clicks": [{"t": 1, "x": 0.3, "y": 0.4}]})
        self.assertEqual(cursor.load(file, 0.5)["moves"][1], {"t": 1.5, "x": 0.3, "y": 0.4})
        early = cursor.load(file, -0.5)
        self.assertEqual([m["t"] for m in early["moves"]], [0.0, 0.5])   # the place at the start is not lost
        self.assertEqual(early["clicks"], [{"t": 0.5, "x": 0.3, "y": 0.4}])

    def test_a_cap_recording(self):
        self.save("a.cap/recording-meta.json", {"segments": [], "cursors": {
            "0": {"shape": "MacOS|TahoeArrow"}, "3": {"shape": "MacOS|TahoeIBeam"}, "5": {"shape": None}}})
        file = self.save("a.cap/content/segments/segment-0/cursor.json", {
            "moves": [{"cursor_id": "0", "time_ms": 0.0, "x": 0.0, "y": 0.0}, {"cursor_id": "3", "time_ms": 1000.0, "x": 1.0, "y": 0.5},
                      {"cursor_id": "5", "time_ms": 2000.0, "x": 1.0, "y": 0.5}],
            "clicks": [{"cursor_num": 0, "cursor_id": "0", "time_ms": 500.0, "down": True}, {"cursor_num": 0, "cursor_id": "0", "time_ms": 600.0, "down": False}]})
        got = cursor.load(file)
        self.assertEqual([m.get("shape") for m in got["moves"]], [None, "text", None])
        self.assertEqual(got["clicks"], [{"t": 0.5, "x": 0.5, "y": 0.25}])

    def test_a_wrong_file_gives_a_clear_sentence(self):
        for data in ({"hello": 1}, [], {"moves": [{"t": 1}]}, {"moves": ["a"]}):
            with self.assertRaises(EditError):
                cursor.load(self.save("bad.json", data))


class SmoothMouse(unittest.TestCase):
    def test_at_rest_the_mouse_is_exactly_where_it_was(self):
        # It rests at 0.2, moves in half a second, rests at 0.8.
        got = track([(0, 0.2, 0.5), *((2 + i / 60, 0.2 + 0.6 * i / 30, 0.5) for i in range(31))])
        self.assertAlmostEqual(got.x[40], 0.2, places=6)
        self.assertAlmostEqual(got.x[100], 0.8, places=6)
        self.assertTrue(np.all(np.diff(got.x) >= -1e-9))

    def test_a_shaking_hand_becomes_calm(self):
        shake = np.random.default_rng(1).normal(0, 0.004, 600)
        got = track([(i / 60, 0.2 + i / 1000 + shake[i], 0.5) for i in range(600)], frames=290)
        self.assertLess(np.abs(np.diff(got.x[20:270], 2)).max() * 1920, 1.2)

    def test_a_click_is_on_its_place(self):
        path = [(i / 60, 0.5 + 0.3 * np.sin(i / 12), 0.5) for i in range(600)]
        clicks = [(4.0, 0.5 + 0.3 * np.sin(20), 0.5)]
        got = track(path, clicks, frames=290)
        self.assertLess(abs(got.x[120] - clicks[0][1]) * 1920, 3)
        self.assertEqual(len(got.rings(125)), 1)
        self.assertEqual(got.rings(119) + got.rings(150), [])
        self.assertGreater(got.pressed(121), 0.9)

    def test_a_mouse_on_another_screen_is_not_drawn(self):
        got = track([(0, 0.5, 0.5), (5, 0.5, 0.5), (5.2, 1.4, 0.5)])
        self.assertTrue(got.seen[30] and not got.seen[300])


class DrawMouse(unittest.TestCase):
    def test_the_tip_is_on_the_place(self):
        for shape in ("arrow", "text", "hand"):
            canvas = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
            cursor.draw(canvas, 150.5, 120.25, shape, 1.5)
            solid = np.argwhere(np.asarray(canvas)[..., 3] > 200)
            self.assertGreater(len(solid), 100)
            if shape != "text":
                self.assertLess(abs(solid[:, 0].min() - 120), 4)

    def test_it_can_leave_the_picture(self):
        for mode in ("RGB", "RGBA"):
            canvas = Image.new(mode, (100, 80))
            for x, y in ((-5, -5), (99, 79), (-200, 10), (50, 300)):
                cursor.draw(canvas, x, y, "arrow", 2)
                cursor.ring(canvas, x, y, 0.4, 2)

    def test_it_moves_in_parts_of_a_pixel(self):
        def middle(x):
            canvas = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
            cursor.draw(canvas, x, 60, "arrow", 1.5)
            alpha = np.asarray(canvas)[..., 3].astype(float)
            return (alpha.sum(0) * np.arange(200)).sum() / alpha.sum()
        self.assertAlmostEqual(middle(60.5) - middle(60), 0.5, delta=0.1)


class Zooms(unittest.TestCase):
    clips = [clip(0, 0, 100), clip(150, 100, 200)]
    source = np.concatenate([np.arange(0, 100), np.arange(150, 350)])

    def build(self, *zooms, tracks=(None,), clips=None, source=None, takes=None):
        takes, clips = takes or [take(active=TALL)], clips or self.clips
        ready = zoom.checked(zooms, LOOK, takes, tracks, FPS, clips)
        return zoom.moves(ready, clips, takes, tracks, LOOK, FPS, self.source if source is None else source)

    def test_it_glides_in_and_out_without_a_jump_also_over_a_cut(self):
        got, = self.build({"start": 1, "end": 8, "x": 0.1, "y": 0.9, "scale": 2})
        views = np.vstack([TALL, got["views"], TALL])
        self.assertEqual((got["record"], got["frames"]), (30, 160))
        self.assertAlmostEqual(views[80][2], 864, places=3)
        self.assertLess(np.abs(np.diff(views, axis=0)).max(), 110)
        self.assertLess(np.abs(np.diff(views, 2, axis=0)).max(), 20)

    def test_it_stays_inside_the_screen(self):
        got = self.build({"start": 0, "end": 5, "x": 0, "y": 0, "scale": 3}, {"start": 5.2, "end": 9, "x": 1, "y": 1, "scale": 1.5})
        self.assertEqual(len(got), 1)   # nearly touching: one clip that glides across
        for left, top, w, h in got[0]["views"]:
            self.assertTrue(left >= 96 - 1e-6 and top >= -1e-6 and left + w <= 1824 + 1e-6 and top + h <= 1080 + 1e-6)

    def test_it_follows_the_mouse_and_ignores_small_moves(self):
        calm = track([(i / 30, 0.5 + 0.02 * np.sin(i), 0.5) for i in range(300)])
        far = track([(0, 0.2, 0.5), (3, 0.2, 0.5), (3.5, 0.9, 0.5)])
        one, = self.build({"start": 0, "end": 10}, tracks=[calm])
        two, = self.build({"start": 0, "end": 10}, tracks=[far])
        self.assertLess(np.ptp(one["views"][30:225, 0]), 1)
        self.assertGreater(two["views"][200, 0] - two["views"][30, 0], 200)

    def test_an_insert_is_never_zoomed_by_mistake(self):
        takes = [take(300), take(100, start=300, extra=True)]
        clips = [clip(0, 0, 60), clip(300, 60, 10, "phone", 1), clip(60, 70, 60)]
        source = np.concatenate([np.arange(c["source"], c["source"] + c["frames"]) for c in clips])
        got = self.build({"start": 0, "end": 4, "x": 0.5, "y": 0.5}, clips=clips, source=source, takes=takes)
        self.assertEqual([(z["record"], z["frames"]) for z in got], [(0, 60), (70, 60)])

    def test_wrong_zooms_are_refused(self):
        for bad in ({"start": 1, "end": 1}, {"start": 1, "end": 3}, {"start": 1, "end": 3, "x": 0.5}, {"start": 1, "end": 3, "x": 2, "y": 0},
                    {"start": 1, "end": 3, "x": 0.5, "y": 0.5, "scale": 1}, {"start": 99, "end": 100, "x": 0.5, "y": 0.5}):
            with self.assertRaises(EditError):
                self.build(bad)
        with self.assertRaisesRegex(EditError, "overlap"):
            self.build({"start": 1, "end": 4, "x": 0, "y": 0}, {"start": 3, "end": 5, "x": 0, "y": 0})

    def test_clicks_become_zooms(self):
        mouse = track([(0, 0.5, 0.5)], [(6, 0.2, 0.2), (7, 0.3, 0.25), (3.8, 0.9, 0.9), (17, 0.1, 0.1), (18, 0.95, 0.95)])
        mouse.clicks.sort()
        got = zoom.suggest([mouse], [take()], [clip(0, 0, 100), clip(150, 100, 450)], LOOK, FPS)
        self.assertEqual([(z["x"], z["y"]) for z in got][0], (0.25, 0.225))   # the click at 3.8 s was cut
        self.assertTrue(got[0]["start"] < 6 - LOOK["zoom_seconds"] and got[0]["end"] > 7)
        auto = self.build({"start": 0, "end": 12, "auto": True}, tracks=[mouse])
        self.assertEqual(len(auto), 1)
        own = self.build({"start": 0, "end": 12, "auto": True}, {"start": 6, "end": 9, "x": 0.9, "y": 0.9}, tracks=[mouse])
        self.assertEqual([z["frames"] for z in own], [90])   # the own zoom wins


class Covers(unittest.TestCase):
    def test_a_cover_is_never_too_small(self):
        got, = cover.checked([{"start": 1.01, "end": 2.02, "box": [0.1, 0.1, 0.2, 0.05]}], [take(active=TALL)], FPS, (1920, 1080))
        x, y, w, h = got["box"]
        self.assertTrue(x <= 96 + 172.8 and y <= 108 and x + w >= 96 + 518.4 and y + h >= 162)
        self.assertTrue(got["first"] <= 30 and got["last"] >= 61)
        self.assertFalse(any(v % 2 for v in got["box"]))

    def test_wrong_covers_are_refused(self):
        for bad in ({"start": 1, "end": 2}, {"start": 1, "end": 2, "box": [0.9, 0, 0.2, 0.1]}, {"start": 1, "end": 2, "box": [0, 0, 1, 1], "style": "x"},
                    {"start": 2, "end": 1, "box": [0, 0, 1, 1]}, {"start": 50, "end": 51, "box": [0, 0, 1, 1]}):
            with self.assertRaises(EditError):
                cover.checked([bad], [take()], FPS, (1920, 1080))


class Frames(unittest.TestCase):
    def test_the_plate_has_round_windows_where_the_boxes_are(self):
        places = motion.state(LAYOUTS["side"], TALL, (1920, 1080))
        alpha = np.asarray(motion.plate((1920, 1080), [(places[k], 24) for k in ("screen", "camera")], LOOK))[..., 3]
        for left, top, width, height in (places["screen"], places["camera"]):
            x, y = int(left + width / 2), int(top + height / 2)
            row, column = np.flatnonzero(alpha[y, int(left) - 20:int(left + width) + 20] < 128), np.flatnonzero(alpha[int(top) - 20:int(top + height) + 20, x] < 128)
            self.assertLessEqual(abs(row[0] + int(left) - 20 - left), 1)
            self.assertLessEqual(abs(len(row) - width), 1)
            self.assertLessEqual(abs(len(column) - height), 1)
            self.assertEqual(alpha[int(top) + 2, int(left) + 2], 255)   # the corner is covered
        self.assertEqual(alpha[500, 370], 255)

    def test_a_frame_clip_for_each_clip_and_a_plate_for_each_shape(self):
        takes = [take(active=TALL), take(active=WHOLE, start=600)]
        clips = [clip(0, 0, 100), clip(200, 100, 50, "corner"), clip(250, 150, 80), clip(600, 230, 40, number=1)]
        items, needed = motion.frame_items(clips, takes, LAYOUTS, [{"record": 90, "frames": 20}])
        self.assertEqual([(i["file"], i["record"], i["frames"]) for i in items],
                         [("frame-side.mov", 0, 90), ("frame-side.mov", 150, 80), ("frame-side-2.mov", 230, 40)])
        self.assertEqual({k: v[2] for k, v in needed.items()}, {"frame-side.mov": 90, "frame-side-2.mov": 40})


class RestingMouse(unittest.TestCase):
    def test_a_rest_is_found_and_no_frame_is_lost(self):
        # Rests, moves from 5 to 6 s, rests, clicks at 12 s.
        mouse = track([(0, 0.2, 0.5), *((5 + i / 60, 0.2 + 0.01 * i, 0.5) for i in range(61))], [(12, 0.8, 0.5)])
        got = scene([clip(0, 0, 600)], [mouse]).pieces(0, 600)
        self.assertEqual([r for _, _, r in got], [True, False, True, False, True])
        self.assertEqual(sum(n for _, n, _ in got), 600)
        self.assertEqual([a for a, _, _ in got][1:], [a + n for a, n, _ in got][:-1])
        self.assertTrue(got[1][0] <= 150 and got[1][0] + got[1][1] >= 180 and got[3][0] <= 360 and got[3][0] + got[3][1] >= 373)


class LayoutChanges(unittest.TestCase):
    def test_they_lie_over_the_change_and_never_touch(self):
        clips = [clip(0, 0, 100), clip(100, 100, 6, "camera"), clip(106, 106, 50), clip(400, 156, 30, "corner"), clip(700, 186, 30, "phone", 1)]
        got = motion.changes(clips, 0.5, FPS)
        self.assertEqual([(g["from"], g["to"]) for g in got], [("side", "camera"), ("camera", "side"), ("side", "corner")])
        for a, b in zip(got, got[1:]):
            self.assertLessEqual(a["record"] + a["frames"], b["record"])
        self.assertEqual(motion.changes(clips, 0, FPS), [])
        self.assertEqual(len(motion.changes(clips, 0.5, FPS, busy=[(150, 40)])), 2)

    def test_it_starts_and_ends_as_the_layouts_look(self):
        screen, camera = Image.new("RGB", (1920, 1080), (200, 40, 40)), Image.new("RGB", (1920, 1080), (40, 40, 200))
        side, full = (motion.state(LAYOUTS[k], TALL, (1920, 1080)) for k in ("side", "camera"))
        first, last = (np.asarray(motion.between(side, full, p, screen, camera, TALL, LOOK)) for p in (0, 1))
        self.assertEqual(tuple(first[540, 1000]), (200, 40, 40))
        self.assertEqual(tuple(first[540, 200]), (40, 40, 200))
        self.assertEqual(tuple(first[5, 5]), motion.rgb(LOOK["background"]))
        self.assertTrue(np.all(last == (40, 40, 200)))


class Painted(unittest.TestCase):
    def test_a_highlight_darkens_the_rest(self):
        s = scene([clip(0, 0, 600)])
        s.add_highlights([{"start": 1, "end": 5, "box": [0.25, 0.25, 0.5, 0.5]}])
        self.assertEqual(s.something(), [(30, 120)])
        canvas = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
        s.paint(canvas, 90, WHOLE)
        self.assertAlmostEqual(canvas.getpixel((50, 50))[3], 255 * LOOK["highlight_dim"], delta=1)
        self.assertEqual(canvas.getpixel((960, 540))[3], 0)
        with self.assertRaisesRegex(EditError, "two highlights"):
            s.add_highlights([{"start": 1, "end": 5, "box": [0, 0, 1, 1]}, {"start": 4, "end": 6, "box": [0, 0, 1, 1]}])

    def test_without_mouse_data_there_is_nothing_to_draw(self):
        self.assertEqual(scene([clip(0, 0, 600)]).something(), [])

    def test_the_mouse_is_on_the_same_thing_in_a_zoom(self):
        s = scene([clip(0, 0, 600)], [track([(0, 0.75, 0.75)])])
        for view, x, y in ((WHOLE, 1440, 810), ([960, 540, 960, 540], 960, 540)):
            canvas = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
            s.paint(canvas, 100, view)
            top, left = np.argwhere(np.asarray(canvas)[..., 3] > 200).min(axis=0)
            self.assertLess(max(abs(top - y), abs(left - x)), 6)


class Preview(unittest.TestCase):
    def test_an_insert_starts_a_new_run(self):
        got = preview.runs([clip(0, 0, 60), clip(90, 60, 10), clip(300, 70, 20), clip(120, 90, 30)])
        self.assertEqual([[c["source"] for c in run] for run in got], [[0, 90, 300], [120]])

    def test_pieces_of_one_film_are_opened_once(self):
        items = [{"file": "cursor.mov", "record": r, "frames": n, "offset": o} for r, n, o in ((0, 50, 0), (50, 30, 50), (90, 10, 80))]
        self.assertEqual([(i["record"], i["frames"], i["offset"]) for i in preview.joined(items)], [(0, 80, 0), (90, 10, 80)])

    def test_a_part_of_the_edit_shows_the_same_frames(self):
        plan = {"frames": 100, "clips": [clip(200, 0, 40), clip(300, 40, 60)], "graphics": [{"file": "g.mov", "record": 30, "frames": 30}],
                "layers": [{"track": "zoom", "file": "z.mp4", "record": 10, "frames": 80, "offset": 5}, {"track": "zoom", "file": "y.mp4", "record": 95, "frames": 5}]}
        got = preview.section(plan, 50, 40)
        self.assertEqual([(c["source"], c["record"], c["frames"]) for c in got["clips"]], [(310, 0, 40)])
        self.assertEqual([(i["record"], i["frames"], i["offset"]) for i in got["layers"] + got["graphics"]], [(0, 40, 45), (0, 10, 20)])

    def test_the_boxes_are_the_boxes_of_resolve(self):
        plan = {"fps": FPS, "width": 1920, "height": 1080, "camera": True, "frames": 60, "graphics": [], "takes": [take(active=TALL)], "clips": [clip(0, 0, 60)]}
        graph, _ = preview.picture(plan, CONF, Path("/media"), (1920, 1080))
        text = ";".join(graph.filters)
        for key, source, center in (("screen", TALL, 0.5), ("camera", WHOLE, LOOK["camera_center"])):
            box = frame.boxes(LAYOUTS["side"], TALL, 1920, 1080)[key]
            v = frame.resolve_values(box, source, 1920, 1080, center)
            left, top = 960 + v["Pan"] + v["ZoomX"] * (v["CropLeft"] - 960), 540 - v["Tilt"] + v["ZoomY"] * (v["CropTop"] - 540)
            self.assertIn(f"overlay=x={round(left)}:y={round(top)}:", text)
            self.assertIn(f"crop={round(1920 - v['CropLeft'] - v['CropRight'])}:{round(1080 - v['CropTop'] - v['CropBottom'])}:"
                          f"{round(v['CropLeft'])}:{round(v['CropTop'])}", text)


class InResolve(unittest.TestCase):
    plan = {"fps": FPS, "width": 1920, "height": 1080, "camera": True, "takes": [take(active=TALL)], "graphics": [{"file": "graphic-01.mov", "record": 5, "frames": 20}],
            "clips": [clip(0, 0, 60), clip(60, 60, 40, "camera")], "source_frames": 600, "screen_file": "screen-covered.mp4", "layers": [
                {"track": "zoom", "file": "zoom-01.mp4", "record": 10, "frames": 50, "offset": 0, "space": "screen", "layout": "side", "take": 0},
                {"track": "zoom", "file": "zoom-01.mp4", "record": 60, "frames": 20, "offset": 50, "space": "screen", "layout": "camera", "take": 0},
                {"track": "frame", "file": "frame-side.mov", "record": 0, "frames": 53, "offset": 0},
                {"track": "sounds", "file": "sound-01.wav", "record": 10, "frames": 9, "offset": 0}]}

    def test_the_tracks_are_in_order_and_keep_their_handles(self):
        doc = timeline.otio("t", self.plan, Path("/media"), LAYOUTS)["tracks"]["children"]
        self.assertEqual([t["name"] for t in doc], ["Screen", "Zoom", "Camera", "Frame", "Diagrams", "Voice", "Sounds"])
        self.assertEqual([(n, i) for _, i, n, _ in build.used_tracks(self.plan, LAYOUTS)],
                         [("screen", 1), ("zoom", 2), ("camera", 3), ("frame", 4), ("diagrams", 5), ("voice", 1), ("sounds", 2)])
        second = doc[1]["children"][2]
        self.assertEqual((second["source_range"]["start_time"]["value"], second["media_references"]["DEFAULT_MEDIA"]["available_range"]["duration"]["value"]), (50, 70))
        self.assertIn("screen-covered.mp4", doc[0]["children"][0]["media_references"]["DEFAULT_MEDIA"]["target_url"])

    def test_a_zoom_sits_exactly_on_the_screen_and_a_frame_is_not_moved(self):
        zoomed, screen = (build.place(n, c, self.plan, LAYOUTS, 0.5) for n, c in (("zoom", self.plan["layers"][0]), ("screen", self.plan["clips"][0])))
        self.assertEqual(zoomed, screen)
        self.assertAlmostEqual(screen["ZoomX"], 1494 / 1728)
        self.assertIsNone(build.place("frame", self.plan["layers"][2], self.plan, LAYOUTS, 0.5))


@unittest.skipUnless(os.environ.get("VAE_FILM_TESTS"), "set VAE_FILM_TESTS=1 to run the tests that make small films")
class Films(unittest.TestCase):
    """Makes real films of a few seconds with ffmpeg."""

    def setUp(self):
        from editor import project
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root, self.old = Path(temporary.name), project.EDITS
        project.EDITS = self.root
        self.addCleanup(lambda: setattr(project, "EDITS", self.old))
        self.folder, media = self.root / "t", self.root / "t" / "media"
        media.mkdir(parents=True)
        # Each of the 150 frames has a unique tone. Step by 17 so a one-frame slip stands out even after lossy encoding.
        def film(name, source):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-frames:v", "150", "-c:v", "libx264", "-g", "30",
                            "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(media / name)], check=True)
        film("screen.mp4", "nullsrc=size=1920x1080:rate=30,format=yuv420p,geq=lum='40+mod(17*N,150)':cb=128:cr=128")
        film("camera.mp4", "color=c=0x3050A0:size=1920x1080:rate=30")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "5", str(media / "voice.wav")], check=True)
        write_json(media / "cursor-0.json", {"moves": moves((0, 0.2, 0.2), (1, 0.8, 0.8)), "clicks": [{"t": 1.2, "x": 0.8, "y": 0.8}]})
        write_json(self.folder / "project.json", {"name": "t", "fps": 30, "width": 1920, "height": 1080, "frames": 150, "camera": True, "takes": [
            take(100, cursor="cursor-0.json"), take(50, start=100, name="phone", extra=True)]})
        write_json(self.folder / "cut.json", {"keeps": [[0, 40], [50, 100], [100, 150]]})

    def tone(self, file, number, spot=(1000, 500)):
        out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(file), "-vf", f"select=eq(n\\,{number}),format=gray,crop=4:4:{spot[0]}:{spot[1]}",
                              "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return float(np.frombuffer(out, np.uint8).mean())

    def test_a_whole_edit(self):
        write_json(self.folder / "edit.json", {
            "inserts": [{"start": 3.5, "end": 4.5, "at": 0.5}], "layouts": [{"start": 0, "end": 3, "layout": "side"}, {"start": 3, "end": 3.4, "layout": "corner"}],
            "zooms": [{"start": 1.7, "end": 3.2, "x": 0.4, "y": 0.4, "scale": 2}],
            "covers": [{"start": 2, "end": 3, "box": [0.0, 0.8, 0.2, 0.2], "style": "blur"}]})
        self.assertEqual(motion.run("t"), 0)
        self.assertEqual(timeline.run("t"), 0)
        long = preview.PIECE_SECONDS
        preview.PIECE_SECONDS = 1          # joins in the middle of a zoom and of an insert
        self.addCleanup(setattr, preview, "PIECE_SECONDS", long)
        self.assertEqual(preview.run("t", full=True), 0)
        # 15 frames of the main film, 30 of the insert (from 105), then the main film again.
        # Limited-range luma is converted to full-range gray. Several H.264 and RGB conversions can shift it by four levels.
        plan = json.loads((self.folder / "timeline.json").read_text())
        source = [c["source"] + i for c in plan["clips"] for i in range(c["frames"])]
        self.assertEqual(source[14:17], [14, 105, 106])
        for number in (3, 14, 15, 30, 44, 45, 60, 90, 105, 110, 119):
            expected = (24 + (17 * source[number]) % 150) * 255 / 219
            self.assertAlmostEqual(self.tone(self.folder / "final.mp4", number), expected, delta=5, msg=f"frame {number}")


if __name__ == "__main__":
    unittest.main()
