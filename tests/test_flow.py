"""The way from files to the finished timeline: new, B-roll, make, the timeline file, Resolve, the commands."""
import contextlib
import inspect
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from editor import __main__ as commands
from editor import broll, cut, files, frame, layers, make, media, preview, project, stills, timeline, transcribe
from editor.project import EMPTY_EDIT, ROOT, EditError, read_json, settings, write_json
from editor.resolve import build

FPS = 30
TAKES = [{"name": "main", "extra": False, "start": 0, "frames": 300, "active": [96, 0, 1728, 1080], "cursor": None},
         {"name": "phone", "extra": True, "start": 300, "frames": 300, "active": [656, 0, 608, 1080], "cursor": None}]


def quiet(work, *args, **more):
    """Call it and catch what it prints: (result, text)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        return work(*args, **more), out.getvalue()


class Edit(unittest.TestCase):
    """An edit in a temporary folder: 300 frames of screen and camera, then 300 frames from a phone."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for where, name, value in ((project, "EDITS", self.root / "edits"), (broll, "LIBRARY", self.root / "library")):
            patch = mock.patch.object(where, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.folder = self.root / "edits" / "t"
        (self.folder / "media").mkdir(parents=True)
        write_json(self.folder / "project.json", {"name": "t", "fps": FPS, "width": 1920, "height": 1080, "frames": 600, "camera": True,
                                                  "system": True, "takes": TAKES})
        write_json(self.folder / "cut.json", {"keeps": [[30, 90], [150, 240], [330, 400]], "asked": {"cuts": [], "system_sound": []}})
        self.edit(inserts=[{"start": 11, "end": 13, "at": 5.5}])

    def edit(self, **parts):
        write_json(self.folder / "edit.json", parts)

    def touch(self, *names):
        for name in names:
            (self.folder / "media" / name).touch()


class New(unittest.TestCase):
    def test_a_picture_is_placed_as_large_as_it_fits(self):
        self.assertEqual(media.placed((1920, 1080), 1920, 1080), [0, 0, 1920, 1080])
        self.assertEqual(media.placed((1920, 1200), 1920, 1080), [96, 0, 1728, 1080])
        self.assertEqual(media.placed((1080, 1920), 1920, 1080), [656, 0, 608, 1080])

    def test_a_phone_that_was_held_upright_is_read_upright(self):
        for turn, size in ((None, (1920, 1080)), (-90, (1080, 1920)), (180, (1920, 1080))):
            stream = {"codec_type": "video", "width": 1920, "height": 1080, **({"side_data_list": [{"rotation": turn}]} if turn else {})}
            with mock.patch.object(media, "probe", lambda _: {"streams": [stream]}):
                self.assertEqual(media.picture_size(Path("a.mov")), size)

    def test_every_recording_gets_its_own_name(self):
        takes = [{"screen": "/a/Screen 1.mp4"}, {"screen": "/a/b.mp4"}, *({"screen": f"/{n}/My Phone.MOV", "extra": True} for n in "xy")]
        self.assertEqual(media.take_names(takes), ["main", "main-2", "my-phone", "my-phone-2"])

    def test_a_cap_recording_brings_the_system_sound_and_the_mouse(self):
        with tempfile.TemporaryDirectory() as folder:
            write_json(Path(folder, "recording-meta.json"), {"segments": [{
                "display": {"path": "d.mp4", "start_time": 0.2}, "camera": {"path": "c.mp4", "start_time": 0.5}, "mic": {"path": "m.ogg"},
                "system_audio": {"path": "s.ogg", "start_time": 0.3}, "cursor": "cursor.json"}]})
            take, = media.cap_takes(Path(folder))
        self.assertEqual((take["system"].name, take["cursor"].name), ("s.ogg", "cursor.json"))
        self.assertAlmostEqual(take["system_late"], 0.1)
        self.assertAlmostEqual(take["cursor_late"], -0.2)

    def test_the_sound_of_the_screen_file_is_the_computer_when_the_voice_is_another_file(self):
        with tempfile.TemporaryDirectory() as folder:
            files = {k: Path(folder, k) for k in ("screen", "camera", "voice")}
            for file in files.values():
                file.touch()
            with mock.patch.object(media, "has_audio", lambda path: True):
                take = dict(files)
                media.find_sounds(take)
                self.assertEqual(take["system"], files["screen"])
                alone = {"screen": files["screen"]}
                media.find_sounds(alone)
                self.assertEqual((alone["voice"], alone.get("system")), (files["screen"], None))
            with mock.patch.object(media, "has_audio", lambda path: False), self.assertRaisesRegex(EditError, "B-roll"):
                media.find_sounds({"screen": files["screen"], "extra": True})

    def test_the_transcript_says_where_each_recording_begins(self):
        words = [{"start": 1, "end": 2, "word": "Hello."}, {"start": 9.9, "end": 11, "word": "Phone."}]
        text = transcribe.readable(words, TAKES, FPS)
        self.assertRegex(text, r"(?s)# main: 0\.0 to 10\.0 s\n.*Hello\..*# phone: 10\.0 to 20\.0 s, an extra.*Phone\.")
        self.assertEqual(transcribe.readable(words[:1], TAKES[:1], FPS), "[1.00 - 2.00] Hello.\n")

    def test_a_camera_that_started_later_is_heard(self):
        chance = np.random.default_rng(1)
        spoken = np.repeat(chance.random(400) > 0.5, 1600) * chance.normal(size=640000) * 0.2
        room = chance.normal(size=640000) * 0.01
        for shift in (0.8, -1.3):
            missed = round(abs(shift) * 16000)
            heard = spoken[missed:] * 0.2 if shift > 0 else np.concatenate([np.zeros(missed), spoken * 0.2])[:640000]
            apart, sure = media.later(spoken, heard + room[:len(heard)])
            self.assertAlmostEqual(apart, shift, places=2)
            self.assertGreater(sure, 0.4)
        self.assertLess(media.later(spoken, room)[1], 0.2)
        self.assertEqual(media.later(spoken, np.zeros(640000)), (0.0, 0.0))

    def test_whisper_gets_the_name_it_knows(self):
        self.assertEqual([transcribe.timing(m) for m in ("small.en", "large-v3", "large-v3-turbo-q5_0")], ["small.en", "large.v3", "large.v3.turbo"])


class Lock(Edit):
    def test_a_changed_cut_stops_everything_and_names_the_command(self):
        self.assertTrue(layers.clips(self.folder))
        self.edit(cuts=[{"start": 1, "end": 2}])
        with self.assertRaisesRegex(EditError, "bin/vae cut t"):
            layers.clips(self.folder)

    def test_a_noisy_phone_gets_its_own_level(self):
        db = np.full(2000, -70.0)
        db[100:500], db[1000:], db[1100:1500] = -20, -40, -18      # the noise of the phone is louder than the level of the main voice
        takes = [{**TAKES[0], "frames": 300}, {**TAKES[1], "start": 300}]
        spans = cut.sound(cut.even(db, takes, FPS), cut.threshold(db[:1000]), 0.45)
        self.assertEqual(spans, [(1.0, 5.0), (11.0, 15.0)])
        np.testing.assert_array_equal(cut.even(db, takes[:1], FPS), db)

    def test_without_a_camera_the_screen_stands_in_the_middle(self):
        file = self.folder / "project.json"
        self.assertEqual(layers.clips(self.folder)[0]["layout"], settings()["default_layout"])
        write_json(file, {**read_json(file), "camera": False})
        self.assertEqual({c["layout"] for c in layers.clips(self.folder)}, {settings()["extra_layout"]})

    def test_cut_says_how_long_the_edit_is_without_the_unused_phone(self):
        self.edit()
        with mock.patch.object(cut, "read_audio", lambda *_: np.zeros(1)), mock.patch.object(cut, "plan", lambda *_, **__: {
                "keeps": [[30, 90], [330, 400]], "warnings": [], "words_lost": []}):
            _, text = quiet(cut.run, "t")
        self.assertIn("cut 2.0 s, 1 clips", text)


class Broll(Edit):
    def run_with_photo(self, **item):
        Image.new("RGB", (400, 300), "#ff0000").save(self.folder / "media" / "a.png")
        seen = {}

        def write(path, pictures, fps, size, alpha=False):
            seen["pictures"] = [np.asarray(p) for p in pictures]
            path.touch()
            return len(seen["pictures"])
        with mock.patch.object(broll.film, "write", write):
            self.edit(broll=[{"at": 1, "seconds": 2, "file": "a.png", **item}])
            code, _ = quiet(broll.run, "t")
        return code, seen["pictures"]

    def test_a_photo_fills_the_recorded_screen_and_nothing_else(self):
        code, pictures = self.run_with_photo()
        self.assertEqual((code, len(pictures)), (0, 60))
        for picture in (pictures[0], pictures[-1]):
            self.assertEqual(picture[540, 96:1824, 0].min(), 255)
            self.assertEqual(picture[540, :95].max(), 0)
        item, = layers.read(self.folder, ["broll"])["items"]
        self.assertEqual((item["track"], item["record"], item["frames"], item["space"]), ("broll", 0, 60, "screen"))

    def test_broll_ends_where_another_recording_starts(self):
        self.edit(inserts=[{"start": 11, "end": 13, "at": 5.5}], broll=[{"at": 5.2, "seconds": 2, "file": "a.png"}])
        Image.new("RGB", (400, 300), "#ff0000").save(self.folder / "media" / "a.png")
        with mock.patch.object(broll.film, "write", lambda path, pictures, fps, size, alpha=False: path.touch()):
            _, text = quiet(broll.run, "t")
        item, = layers.read(self.folder, ["broll"])["items"]
        self.assertEqual((item["record"], item["frames"], item["take"]), (66, 9, 0))
        self.assertIn("ends 1.7 s earlier", text)

    def test_broll_under_the_full_camera_is_refused(self):
        self.edit(broll=[{"at": 1, "seconds": 2, "file": "a.png"}], layouts=[{"start": 0, "end": 10, "layout": "camera"}])
        self.touch("a.png")
        with self.assertRaisesRegex(EditError, "nobody sees it"):
            quiet(broll.run, "t")

    def test_a_missing_file_says_where_it_was_searched(self):
        self.edit(broll=[{"at": 1, "seconds": 2, "file": "none.mp4"}])
        with self.assertRaisesRegex(EditError, "none.mp4.*library"):
            quiet(broll.run, "t")

    def test_an_upright_film_is_shown_whole_and_a_wide_one_fills_the_screen(self):
        self.assertIn("overlay", broll.look((1080, 1920), [96, 0, 1728, 1080], FPS))
        self.assertEqual(broll.look((1920, 1080), [96, 0, 1728, 1080], FPS), "fps=30,scale=1920:1080,crop=1728:1080")

    def test_the_library_keeps_what_was_written_about_a_film(self):
        (self.root / "library").mkdir()
        Image.new("RGB", (800, 600)).save(self.root / "library" / "hill.jpg")
        quiet(broll.library)
        listing = self.root / "library" / "library.json"
        known = read_json(listing)
        known["hill.jpg"]["shows"] = "a hill"
        write_json(listing, known)
        _, text = quiet(broll.library)
        self.assertIn("a hill", text)
        self.assertIn("1 file(s), 0 new", text)
        self.assertTrue((self.root / "library" / "stills" / "hill.jpg.jpg").is_file())


    def test_one_bad_photo_does_not_stop_the_library(self):
        folder = self.root / "library"
        folder.mkdir()
        (folder / "broken.heic").write_bytes(b"no photo")
        (folder / "broken.jpg").write_bytes(b"no photo")
        Image.new("RGB", (80, 60)).save(folder / "good.png")
        _, text = quiet(broll.library)
        self.assertIn("broken.heic  LEFT OUT", text)
        self.assertIn("PASS: 1 file(s), 1 new, 2 left out", text)
        self.edit(broll=[{"at": 1, "seconds": 2, "file": "broken.jpg"}])
        with self.assertRaisesRegex(EditError, "broken.jpg.*save it as JPG"):
            quiet(broll.run, "t")

    @unittest.skipUnless(shutil.which("sips"), "only a Mac reads HEIC")
    def test_a_photo_from_an_iphone_can_be_used(self):
        tags = Image.Exif()
        tags[0x0112] = 6         # held upright: the picture has to be turned
        Image.new("RGB", (640, 480), (200, 40, 40)).save(self.root / "a.jpg", exif=tags)
        subprocess.run(["sips", "-s", "format", "heic", str(self.root / "a.jpg"), "--out", str(self.root / "a.heic")], capture_output=True, check=True)
        picture = broll.photo(self.root / "a.heic")
        self.assertEqual(picture.size, (480, 640))
        self.assertGreater(picture.getpixel((200, 200))[0], 150)

    def test_a_film_is_copied_into_the_library_but_never_over_another(self):
        new = self.root / "hill.png"
        Image.new("RGB", (80, 60)).save(new)
        _, text = quiet(broll.library, [new])
        self.assertIn("PASS: 1 file(s), 1 new", text)
        Image.new("RGB", (800, 60)).save(new)
        with self.assertRaisesRegex(EditError, "another hill.png"):
            quiet(broll.library, [new])


class Look(Edit):
    def test_files_says_what_each_recording_is(self):
        folder = self.root / "my video"
        (folder / "a.cap").mkdir(parents=True)
        write_json(folder / "mouse.json", {"moves": [], "clicks": []})
        Image.new("RGB", (80, 60)).save(folder / "b.png")
        for name in ("screen.mp4", "voice.wav", "notes.txt"):
            (folder / name).touch()

        def probe(path):
            if path.suffix == ".txt":
                raise EditError("cannot read")
            film = [{"codec_type": "video", "width": 1920, "height": 1080}] if path.suffix == ".mp4" else [{"codec_type": "audio"}]
            return {"streams": film, "format": {"duration": "61"}}
        with mock.patch.object(files, "probe", probe), mock.patch.object(files, "strip") as strip:
            _, text = quiet(files.run, [folder])
        for line in ("a Cap recording: use --cap", "photo", "mouse data", "not a recording", "film 1920x1080, no sound, 61.0 s (1:01)", "sound only", "PASS: 6 file(s)"):
            self.assertIn(line, text)
        self.assertEqual(strip.call_count, 2)
        with self.assertRaisesRegex(EditError, "there is no"):
            files.run([self.root / "nowhere"])

    def test_stills_cover_the_whole_edit(self):
        write_json(self.folder / "timeline.json", {"frames": 330, "fps": FPS})
        with mock.patch.object(stills, "ready"), mock.patch.object(stills, "ffmpeg", lambda *a: Image.new("RGB", (64, 36)).save(a[-1])):
            _, text = quiet(stills.run, "t")
            self.assertIn("PASS: 4 still(s) on 1 sheet(s)", text)
            _, text = quiet(stills.run, "t", at=[2, 10.9])
            self.assertIn("at-0002.00.jpg", text)
            self.assertTrue((self.folder / "stills" / "sheet-01.jpg").is_file())
            with self.assertRaisesRegex(EditError, "no second 12"):
                stills.run("t", at=[12])


class Make(Edit):
    def make(self, fails=()):
        done = []

        def do(folder, step):
            done.append(step)
            if step in layers.USES and step not in fails:
                layers.write(folder, step, [])
            return step, 1 if step in fails else 0, ""
        with mock.patch.object(make, "do", do):
            code, text = quiet(make.run, "t")
        return code, done, text

    def test_the_order_and_what_is_not_done_twice(self):
        code, done, _ = self.make()
        self.assertEqual((code, done[0], sorted(done[1:5]), done[5:]),
                         (0, "motion", ["broll", "chapters", "graphics", "hook"], ["sound", "timeline", "preview", "check"]))
        self.assertEqual(self.make()[1], ["timeline", "preview", "check"])
        self.edit(inserts=[{"start": 11, "end": 13, "at": 5.5}], zooms=[{"start": 1, "end": 2, "x": 0.5, "y": 0.5}])
        self.assertEqual(self.make()[1], ["motion", "sound", "timeline", "preview", "check"])

    def test_it_stops_at_the_first_fail_and_goes_on_from_there(self):
        code, done, text = self.make(fails=["hook"])
        self.assertEqual((code, len(done)), (1, 5))
        self.assertIn("FAIL: hook", text)
        self.assertEqual(self.make()[1], ["hook", "sound", "timeline", "preview", "check"])

    def test_the_report_adds_the_times_of_each_step(self):
        with open(self.folder / "times.json", "w") as file:
            for step, started, seconds in (("cut", 100, 2), ("motion", 110, 60), ("motion", 300, 30)):
                file.write(json.dumps({"step": step, "started": started, "seconds": seconds}) + "\n")
        _, text = quiet(make.report, "t")
        self.assertRegex(text, r"1:30  motion, 2 times")
        self.assertRegex(text, r"3:50  from the first command to the last")
        self.assertIn("/cost", text)


# --- a stand-in for Resolve that reads the timeline file like the real one ---

class Clip:
    def __init__(self, start, child):
        self.start, self.child, self.values = start, child, {}

    def GetStart(self): return self.start
    def GetEnd(self): return self.start + self.frames
    def GetName(self): return self.child["name"]
    def GetMediaPoolItem(self): return object()
    def SetProperty(self, key, value): self.values[key] = value; return True
    def GetProperty(self, key): return self.values.get(key)

    @property
    def frames(self):
        time = self.child["source_range"]["duration"]
        return round(time["value"] / time["rate"] * FPS)


class Timeline:
    def __init__(self, name, file):
        self.name, self.markers, self.tracks, count = name, [], {}, {}
        for track in json.loads(Path(file).read_text())["tracks"]["children"]:
            kind = track["kind"].lower()
            count[kind] = count.get(kind, 0) + 1
            at, clips = 108000, []
            for child in track["children"]:
                clip = Clip(at, child)
                at += clip.frames
                if child["OTIO_SCHEMA"] == "Clip.2":
                    clips.append(clip)
            self.tracks[kind, count[kind]] = clips

    def GetName(self): return self.name
    def GetStartFrame(self): return 108000
    def GetItemListInTrack(self, kind, index): return self.tracks.get((kind, index), [])
    def AddMarker(self, *marker): self.markers.append(marker)


class Resolve:
    """The program, its project manager, project and media pool in one."""

    def __init__(self): self.timelines, self.set, self.change = [], {"timelineFrameRate": "30"}, None
    def GetProjectManager(self): return self
    def LoadProject(self, name): return self
    def SaveProject(self): return True
    def GetMediaPool(self): return self
    def GetTimelineCount(self): return len(self.timelines)
    def GetTimelineByIndex(self, index): return self.timelines[index - 1]
    def SetSetting(self, key, value): self.set[key] = value
    def GetSetting(self, key): return self.set[key]
    def SetCurrentTimeline(self, timeline): return True

    def ImportTimelineFromFile(self, file, options):
        self.timelines.append(Timeline(options["timelineName"], file))
        if self.change:
            self.change(self.timelines[-1])
        return self.timelines[-1]


class Tracks(Edit):
    """Every track once, on the way from the layers to Resolve."""

    def setUp(self):
        super().setUp()
        self.edit(inserts=[{"start": 11, "end": 13, "at": 5.5}], layouts=[{"start": 6, "end": 7, "layout": "camera"}],
                  graphics=[{"at": 7, "seconds": 0.5, "title": "A"}], chapters=[{"at": 0, "title": "Start"}, {"at": 7, "title": "End"}])
        self.touch("cursor.mov", "zoom-01.mp4", "broll-01.mp4", "frame-side.mov", "chapter-01.mov", "hook.mp4", "graphic-01.mov",
                   "system-01.wav", "sound-01.wav", "music-01.wav")

        def item(track, file, record, frames, **more):
            return {"track": track, "file": file, "record": record, "frames": frames, **more}
        layers.write(self.folder, "motion", [item("cursor", "cursor.mov", 0, 210, space="screen"), item("zoom", "zoom-01.mp4", 20, 50, space="screen"),
                                             item("frame", "frame-side.mov", 0, 60)])
        layers.write(self.folder, "broll", [item("broll", "broll-01.mp4", 80, 30, space="screen")])
        layers.write(self.folder, "chapters", [item("chapters", "chapter-01.mov", 160, 40)])
        layers.write(self.folder, "hook", [item("hook", "hook.mp4", 0, 40)], scenes=[0])
        layers.write(self.folder, "sound", [item("system", "system-01.wav", 30, 20), item("sounds", "sound-01.wav", 5, 9), item("music", "music-01.wav", 0, 90)])

    def build(self, resolve):
        with mock.patch.object(timeline, "duration", lambda path: 15.0 if path.suffix == ".mov" and "graphic" in path.name else 10.0):
            quiet(timeline.run, "t")
        return quiet(build.run, "t", resolve)

    def test_the_file_has_all_tracks_in_order_and_each_ends_in_time(self):
        self.build(Resolve())
        plan, doc = read_json(self.folder / "timeline.json"), read_json(self.folder / "timeline.otio")
        rows = doc["tracks"]["children"]
        self.assertEqual([r["name"] for r in rows if r["kind"] == "Video"],
                         ["Screen", "Cursor", "Zoom", "B-roll", "Camera", "Frame", "Diagrams", "Chapters", "Hook"])
        self.assertEqual([r["name"] for r in rows if r["kind"] == "Audio"], ["Voice", "System", "Sounds", "Music"])
        for row in rows:
            seconds = sum(c["source_range"]["duration"]["value"] / c["source_range"]["duration"]["rate"] for c in row["children"])
            self.assertLessEqual(round(seconds * FPS), plan["frames"], row["name"])
            for child in row["children"]:
                if child["OTIO_SCHEMA"] == "Clip.2":
                    whole, used = child["media_references"]["DEFAULT_MEDIA"]["available_range"], child["source_range"]
                    self.assertLessEqual(used["start_time"]["value"] + used["duration"]["value"], whole["duration"]["value"], row["name"])

    def test_the_free_version_gets_one_picture_and_everything_over_it(self):
        with mock.patch.object(timeline, "draw_picture") as drawn, mock.patch.object(timeline, "duration", lambda path: 10.0):
            quiet(timeline.run, "t", free=True)
        self.assertEqual(drawn.call_count, 1)
        picture, *over = read_json(self.folder / "timeline-free.otio")["tracks"]["children"]
        self.assertEqual([t["name"] for t in over], ["Diagrams", "Chapters", "Hook", "Voice", "System", "Sounds", "Music"])
        at = 0
        for clip in picture["children"]:      # one film on the clock of the edit
            self.assertEqual(clip["source_range"]["start_time"]["value"], at)
            at += clip["source_range"]["duration"]["value"]
        self.assertEqual(at, read_json(self.folder / "timeline.json")["frames"])
        self.build(Resolve())
        self.assertFalse((self.folder / "timeline-free.otio").exists())      # an old one would show an older edit

    def test_opentimelineio_reads_all_of_it(self):
        try:
            import opentimelineio
        except ImportError:
            self.skipTest("opentimelineio is not installed")
        self.build(Resolve())
        read = opentimelineio.adapters.read_from_file(str(self.folder / "timeline.otio"), "otio_json")
        self.assertEqual([len(read.video_tracks()), len(read.audio_tracks())], [9, 4])

    def test_resolve_gets_every_clip_at_its_place_in_a_new_version(self):
        resolve = Resolve()
        for version in (1, 2):
            (code, text) = self.build(resolve)
            self.assertEqual(code, 0, text)
            self.assertIn(f"timeline: t v{version}", text)
        plan, held = read_json(self.folder / "timeline.json"), resolve.timelines[-1]
        side = settings()["layouts"]["side"]
        box = frame.boxes(side, TAKES[0]["active"], 1920, 1080)
        screen, camera = held.tracks["video", 1][0].values, held.tracks["video", 5][0].values
        self.assertEqual(screen, frame.resolve_values(box["screen"], TAKES[0]["active"], 1920, 1080))
        self.assertAlmostEqual(camera["ZoomY"], side["camera"][3] / 1080)
        self.assertEqual(held.tracks["video", 2][0].values, screen)      # the mouse goes where the screen goes
        for full in (6, 7, 8, 9):
            self.assertEqual(held.tracks["video", full][0].values, {})
        self.assertEqual([m[0] for m in held.markers], [c["record"] for c in plan["chapters"]])

    def test_a_clip_that_slipped_or_is_lost_is_a_fail(self):
        def slip(held): held.tracks["video", 3][0].start += 1
        def lose(held): held.tracks["audio", 3].pop()
        for change, track in ((slip, "V3 zoom"), (lose, "A3 sounds")):
            resolve = Resolve()
            resolve.change = change
            code, text = self.build(resolve)
            self.assertEqual(code, 1)
            self.assertIn(track, text)

    def test_an_old_timeline_is_not_sent_to_resolve(self):
        self.build(Resolve())
        write_json(self.folder / "cut.json", {"keeps": [[30, 90], [150, 230], [330, 400]]})
        with self.assertRaisesRegex(EditError, "bin/vae"):
            quiet(build.run, "t", Resolve())

    def test_a_file_that_is_too_short_is_found(self):
        with mock.patch.object(timeline, "duration", lambda path: 1.0), self.assertRaisesRegex(EditError, "shorter than its place"):
            quiet(timeline.run, "t")


class Sizes(unittest.TestCase):
    def test_the_preview_shows_the_same_part_whatever_the_size_of_the_edit(self):
        seen = []
        for width, height in ((1920, 1080), (960, 540), (3840, 2160)):
            k = width / 1920
            plan = {"fps": FPS, "width": width, "height": height, "camera": False, "frames": 30, "graphics": [],
                    "takes": [{"active": [96 * k, 0, 1728 * k, height]}], "clips": [{"source": 0, "record": 0, "frames": 30, "layout": "side", "take": 0}]}
            graph, _ = preview.picture(plan, settings(), Path("/media"), (960, 540))
            seen.append([f for f in graph.filters if "crop=" in f])
        self.assertTrue(seen[0])
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[0], seen[2])


class Commands(Edit):
    lines = {"voice": ["voice", "t", "--with", "auphonic", "--strong", "phone"], "motion": ["motion", "t", "--suggest"],
             "graphics": ["graphics", "t", "--only", "2"], "preview": ["preview", "t", "--full"], "review": ["review", "t", "--no-window"],
             "comments": ["comments", "t", "--fixed", "1", "done"], "timeline": ["timeline", "t", "--free"],
             "stills": ["stills", "t", "--at", "1", "2.5"],
             **{c: [c, "t"] for c in ("transcribe", "look", "cut", "chapters", "hook", "broll", "sound", "check", "make")}}

    def test_every_command_fits_the_function_it_calls(self):
        for command, line in self.lines.items():
            with self.subTest(command):
                module, called = import_module(f"editor.{command}"), []
                sign = inspect.signature(module.run)
                with mock.patch.object(module, "run", lambda *a, **k: called.append(sign.bind(*a, **k)) or 0):
                    self.assertEqual(commands.call(commands.parser().parse_args(line)), 0)
                self.assertEqual(called[0].arguments["name"], "t")

    def test_the_help_names_every_command(self):
        for command in ("doctor", "new", "library", "files", "record-cursor", "transcribe-setup", "report", "resolve build", "resolve markers", "resolve render", *self.lines):
            self.assertIn(f"\n  {command} ", commands.__doc__)

    def test_a_command_writes_down_its_time(self):
        with mock.patch("sys.argv", ["vae", "cut", "t"]), mock.patch("shutil.which", lambda _: "/x"), mock.patch.object(cut, "run", lambda name: 0):
            commands.main()
        row = json.loads((self.folder / "times.json").read_text())
        self.assertEqual((row["step"], set(row)), ("cut", {"step", "started", "seconds"}))


class Repository(unittest.TestCase):
    def test_the_example_uses_every_part_once(self):
        edit = read_json(ROOT / "examples" / "edit.json")
        self.assertEqual(set(edit), set(EMPTY_EDIT))
        self.assertTrue(all(edit.values()))

    def test_the_skills_need_no_other_program(self):
        """Claude Code asks before each program that .claude/settings.json does not allow. Then nobody could go away meanwhile."""
        allowed = read_json(ROOT / ".claude" / "settings.json")["permissions"]["allow"]
        self.assertIn("Bash(bin/vae *)", allowed)
        text = (ROOT / ".claude" / "skills" / "edit-video" / "SKILL.md").read_text()
        for block in re.findall(r"(?s)```sh\n(.*?)```", text):
            for line in filter(str.strip, block.splitlines()):
                self.assertTrue(line.strip().startswith("bin/vae "), line)
        self.assertNotRegex(text, r"`(ffmpeg|ffprobe|cp|mv|rm|open|mkdir) ")
        known = set(re.findall(r"^  ([a-z-]+)", commands.__doc__, re.M))
        self.assertLessEqual(set(re.findall(r"bin/vae ([a-z][a-z-]+)", text)), known)

    def test_no_file_knows_one_particular_mac(self):
        home = re.compile(r"/Users/\w+|/home/\w+|\b(?:10|192\.168|100)\.\d+\.\d+\.\d+")
        for file in ROOT.rglob("*"):
            inner = file.relative_to(ROOT)
            if file.is_file() and file.suffix in (".py", ".md", ".sh", ".json", ".html", ".toml") and inner.parts[0] not in ("edits", "library", "config", ".venv"):
                self.assertEqual(home.findall(file.read_text(errors="replace")), [], inner)


if __name__ == "__main__":
    unittest.main()
