"""The shared contract: the edit clock, the layer files, the places in the picture."""
import tempfile
import unittest
from pathlib import Path

from editor import frame, layers
from editor.project import EditError, settings, write_json
from editor.resolve.build import layout_values

LAYOUTS = settings()["layouts"]
WHOLE = [0, 0, 1920, 1080]


class Clock(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        write_json(self.folder / "project.json", {"name": "t", "fps": 30, "width": 1920, "height": 1080, "frames": 600, "camera": True, "takes": [
            {"name": "main", "extra": False, "start": 0, "frames": 300, "active": [96, 0, 1728, 1080], "cursor": None},
            {"name": "phone", "extra": True, "start": 300, "frames": 300, "active": [656, 0, 608, 1080], "cursor": None}]})
        write_json(self.folder / "cut.json", {"keeps": [[30, 90], [150, 240], [330, 400]]})
        self.edit = {"layouts": [{"start": 6, "end": 7, "layout": "camera"}], "inserts": [{"start": 11, "end": 13, "at": 5.5}]}
        write_json(self.folder / "edit.json", self.edit)
        (self.folder / "media").mkdir()
        for name in ("cursor.mov", "pop.wav"):
            (self.folder / "media" / name).touch()

    def test_an_insert_opens_the_edit_and_closes_it_again(self):
        got = [(c["source"], c["record"], c["frames"], c["take"]) for c in layers.clips(self.folder)]
        self.assertEqual(got, [(30, 0, 60, 0), (150, 60, 15, 0), (330, 75, 60, 1), (165, 135, 15, 0), (180, 150, 30, 0), (210, 180, 30, 0)])
        self.assertEqual([c["layout"] for c in layers.clips(self.folder)][2:5:2], [settings()["extra_layout"], "camera"])

    def test_only_files_a_step_made_itself_are_taken_away(self):
        media = self.folder / "media"
        for name in ("sound-01.wav", "music-mine.wav", "sound-07.wav", "sound-check.wav"):
            (media / name).touch()
        layers.write(self.folder, "sound", [{"track": "sounds", "file": "sound-01.wav", "record": 0, "frames": 10},
                                            {"track": "sounds", "file": "pop.wav", "record": 20, "frames": 10}])
        layers.clear(self.folder, "sound")
        self.assertEqual({f.name for f in media.glob("*.wav")}, {"music-mine.wav", "sound-07.wav", "sound-check.wav", "pop.wav"})
        layers.clear(self.folder, "motion")     # never ran: nothing to take away
        self.assertTrue((media / "cursor.mov").is_file())

    def test_a_file_of_the_person_cannot_have_a_name_of_the_editor(self):
        for part in ({"music": [{"start": 0, "end": 3, "file": "Music-01.wav"}]}, {"hook": {"start": 0, "end": 3, "file": "hook.mp4"}},
                     {"hook": {"start": 0, "end": 3, "scenes": [{"at": 0, "look": "card", "file": "zoom-01.mp4"}]}}):
            write_json(self.folder / "edit.json", part)
            with self.assertRaisesRegex(EditError, "another name"):
                layers.clips(self.folder)
        write_json(self.folder / "edit.json", {**self.edit, "music": [{"start": 0, "end": 3, "file": "music-mine.wav"}]})
        layers.clips(self.folder)

    def test_recording_time_is_found_behind_an_insert(self):
        clips = layers.clips(self.folder)
        self.assertEqual([layers.to_record(clips, f) for f in (170, 100, 335)], [140, 60, 80])

    def test_an_insert_outside_an_extra_recording_is_refused(self):
        write_json(self.folder / "edit.json", {"inserts": [{"start": 1, "end": 2, "at": 5}]})
        with self.assertRaises(EditError):
            layers.clips(self.folder)

    def test_a_screen_layer_is_split_where_the_layout_changes(self):
        layers.write(self.folder, "motion", [{"track": "cursor", "file": "cursor.mov", "record": 0, "frames": 210, "space": "screen"}])
        items = layers.read(self.folder)["items"]
        self.assertEqual([(i["record"], i["frames"], i["offset"]) for i in items], [(0, 75, 0), (75, 60, 75), (135, 15, 135), (150, 30, 150), (180, 30, 180)])

    def test_a_layer_of_an_older_edit_is_refused(self):
        layers.write(self.folder, "motion", [])
        write_json(self.folder / "edit.json", {**self.edit, "zooms": [{"start": 1, "end": 2}]})
        with self.assertRaisesRegex(EditError, "bin/vae motion"):
            layers.read(self.folder)

    def test_a_step_can_read_only_what_it_needs(self):
        layers.write(self.folder, "motion", [])
        layers.write(self.folder, "hook", [])
        write_json(self.folder / "edit.json", {**self.edit, "hook": {"start": 1, "end": 2}})
        self.assertEqual(layers.read(self.folder, ["motion"])["screen_file"], "screen.mp4")
        with self.assertRaisesRegex(EditError, "bin/vae hook"):
            layers.read(self.folder)

    def test_a_new_cover_makes_the_hook_old_too(self):
        layers.write(self.folder, "hook", [])
        write_json(self.folder / "edit.json", {**self.edit, "covers": [{"start": 1, "end": 2, "box": [0, 0, 1, 1]}]})
        layers.write(self.folder, "motion", [], screen_file="screen-covered.mp4")
        with self.assertRaisesRegex(EditError, "bin/vae hook"):
            layers.read(self.folder)

    def test_private_things_that_are_not_covered_stop_the_edit(self):
        write_json(self.folder / "edit.json", {**self.edit, "covers": [{"start": 1, "end": 2, "box": [0, 0, 1, 1]}]})
        with self.assertRaisesRegex(EditError, "not covered yet"):
            layers.read(self.folder)
        layers.write(self.folder, "motion", [], screen_file="screen-covered.mp4")
        self.assertEqual(layers.read(self.folder)["screen_file"], "screen-covered.mp4")

    def test_two_clips_at_one_place_are_refused(self):
        layers.write(self.folder, "sound", [{"track": "sounds", "file": "pop.wav", "record": r, "frames": 12} for r in (10, 15)])
        with self.assertRaises(EditError):
            layers.read(self.folder)


class Places(unittest.TestCase):
    def test_the_corner_camera_stays_where_it_was(self):
        box = frame.boxes(LAYOUTS["corner"], WHOLE, 1920, 1080)["camera"]
        new, old = frame.resolve_values(box, WHOLE, 1920, 1080), layout_values(LAYOUTS["corner"], 1920, 1080)
        for key, value in old.items():
            self.assertAlmostEqual(new[key], value)

    def test_resolve_puts_the_picture_into_the_box(self):
        for box, source in (([388, 77, 1494, 934], [96, 0, 1728, 1080]), ([46, 300, 304, 450], WHOLE), ([690, 60, 540, 960], [656, 0, 608, 1080])):
            v = frame.resolve_values(box, source, 1920, 1080)
            left = 960 + v["Pan"] + v["ZoomX"] * (v["CropLeft"] - 960)
            right = 960 + v["Pan"] + v["ZoomX"] * (960 - v["CropRight"])
            top = 540 - v["Tilt"] + v["ZoomY"] * (v["CropTop"] - 540)
            bottom = 540 - v["Tilt"] + v["ZoomY"] * (540 - v["CropBottom"])
            for got, want in zip((left, top, right - left, bottom - top), box):
                self.assertAlmostEqual(got, want)
