"""Run with: uv run python -m unittest discover -s tests -v"""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from editor import cut, graphics, preview, timeline, transcribe
from editor.project import EditError, settings
from editor.resolve import build, markers

CONF = settings()
FPS = 30


def voice(*spoken, length=10.0):
    """Levels of a quiet room with a loud voice in the given stretches."""
    db = np.full(int(length * 100), -65.0)
    for a, b in spoken:
        db[int(a * 100):int(b * 100)] = -20.0
    return db


def word(start, end, text):
    return {"start": start, "end": end, "word": text}


def plan(db, words=(), cuts=(), **changes):
    return cut.plan(db, list(words), list(cuts), {**CONF["cut"], **changes}, frames=len(db) * FPS // 100, fps=FPS)


class Cut(unittest.TestCase):
    def test_silence_goes_and_speech_stays(self):
        got = plan(voice((1, 3), (6, 8)))
        self.assertEqual(got["keeps"], [[27, 94], [177, 244]])

    def test_a_short_pause_stays(self):
        self.assertEqual(len(plan(voice((1, 3), (3.3, 5)))["keeps"]), 1)

    def test_a_quiet_word_is_not_clipped(self):
        got = plan(voice((1, 3)), [word(1, 2.9, "loud"), word(5, 5.5, "whisper")])
        self.assertTrue(any(a <= 150 and b >= 165 for a, b in got["keeps"]))
        self.assertEqual(got["words_lost"], [])

    def test_a_filler_word_goes_and_its_neighbours_stay(self):
        words = [word(1, 1.5, "So,"), word(1.8, 2.2, "um,"), word(2.6, 3, "yes")]
        got = plan(voice((1, 1.5), (1.8, 2.2), (2.6, 3)), words)
        self.assertFalse(any(a / FPS < 2.0 < b / FPS for a, b in got["keeps"]))
        self.assertEqual(got["words_lost"], [])
        pause = (got["keeps"][0][1] / FPS - 1.5) + (2.6 - got["keeps"][1][0] / FPS)
        self.assertAlmostEqual(pause, 0.25, delta=0.04)

    def test_a_cough_goes(self):
        got = plan(voice((1, 2), (5, 5.4)), [word(1, 2, "hello")])
        self.assertEqual(len(got["keeps"]), 1)
        self.assertIn("sound without words", [r["why"] for r in got["removed"]])

    def test_a_named_cut_goes_with_its_reason(self):
        got = plan(voice((1, 8)), [word(1, 4, "a")], [{"start": 4, "end": 6, "why": "said twice"}])
        self.assertFalse(any(a / FPS < 5 < b / FPS for a, b in got["keeps"]))
        self.assertIn("said twice", [r["why"] for r in got["removed"]])

    def test_a_word_stretched_over_a_pause_is_pulled_back(self):
        got = plan(voice((1, 3.1), (6, 8)), [word(1, 2, "test"), word(2.1, 6.05, "recording."), word(6, 8, "The")])
        self.assertEqual((got["words_lost"], got["warnings"]), ([], []))
        self.assertFalse(any(a / FPS < 5 < b / FPS for a, b in got["keeps"]))

    def test_an_impossible_word_is_reported_and_keeps_no_silence(self):
        got = plan(voice((1, 5)), [word(1, 5, "now")])
        self.assertTrue(got["warnings"])
        self.assertEqual(got["words_lost"], [])

    def test_an_empty_recording_says_so(self):
        with self.assertRaises(EditError):
            plan(voice((1, 3)), cuts=[{"start": 0, "end": 10}])


class Timeline(unittest.TestCase):
    keeps = [[30, 90], [150, 240]]

    def clips(self, layouts=()):
        return timeline.split_by_layout(self.keeps, layouts, "corner", CONF["layouts"], FPS)

    def test_clips_follow_each_other_without_a_gap(self):
        clips = self.clips([{"start": 6, "end": 7, "layout": "camera"}])
        self.assertEqual([c["layout"] for c in clips], ["corner", "corner", "camera", "corner"])
        at = 0
        for clip in clips:
            self.assertEqual(clip["record"], at)
            at += clip["frames"]
        self.assertEqual(at, 150)

    def test_an_unknown_layout_is_refused(self):
        with self.assertRaises(EditError):
            self.clips([{"start": 1, "end": 2, "layout": "nope"}])

    def test_recording_time_becomes_edit_time(self):
        clips = self.clips()
        self.assertEqual(timeline.to_record(clips, 30), 0)
        self.assertEqual(timeline.to_record(clips, 100), 60)   # inside the cut: the next kept frame
        self.assertEqual(timeline.to_record(clips, 160), 70)
        self.assertIsNone(timeline.to_record(clips, 500))
        self.assertEqual(markers.to_source(clips, 70), 160)

    def test_picture_and_voice_have_the_same_length(self):
        data = {"fps": FPS, "source_frames": 300, "camera": True, "clips": self.clips(),
                "graphics": [{"file": "graphic-01.mov", "record": 20, "frames": 30}]}
        doc = timeline.otio("t", data, Path("/media"), CONF["layouts"])
        json.dumps(doc)
        screen, camera, diagrams, sound = doc["tracks"]["children"]
        for a, b, c in zip(screen["children"], camera["children"], sound["children"]):
            frames = a["source_range"]["duration"]["value"]
            self.assertEqual(frames, b["source_range"]["duration"]["value"])
            self.assertEqual(frames * 1600, c["source_range"]["duration"]["value"])
        self.assertEqual([c["OTIO_SCHEMA"] for c in diagrams["children"]], ["Gap.1", "Clip.2"])

    def test_a_hidden_camera_is_a_gap_in_the_file(self):
        def tracks(*layouts):
            data = {"fps": FPS, "source_frames": 300, "camera": True, "clips": self.clips(layouts), "graphics": []}
            return timeline.otio("t", data, Path("/media"), CONF["layouts"])["tracks"]["children"]
        screen, camera, sound = tracks({"start": 5, "end": 6, "layout": "screen"})
        self.assertEqual([c["OTIO_SCHEMA"] for c in camera["children"]], ["Clip.2", "Gap.1", "Clip.2"])
        self.assertEqual([c["source_range"]["duration"] for c in screen["children"]],
                         [c["source_range"]["duration"] for c in camera["children"]])
        self.assertEqual([t["name"] for t in tracks({"start": 0, "end": 10, "layout": "screen"})], ["Screen", "Voice"])

    def test_opentimelineio_reads_the_file(self):
        try:
            import opentimelineio
        except ImportError:
            self.skipTest("opentimelineio is not installed")
        data = {"fps": FPS, "source_frames": 300, "camera": True, "graphics": [],
                "clips": self.clips([{"start": 5, "end": 6, "layout": "screen"}])}
        read = opentimelineio.adapters.read_from_string(json.dumps(timeline.otio("t", data, Path("/media"), CONF["layouts"])), "otio_json")
        self.assertEqual([len(list(t.find_clips())) for t in read.tracks], [3, 2, 3])
        self.assertEqual(read.tracks[0].duration(), read.tracks[1].duration())
        self.assertEqual(read.tracks[0].duration().to_seconds(), read.tracks[2].duration().to_seconds())

    def test_the_first_chapter_starts_at_zero(self):
        got = timeline.chapter_list([{"at": 6, "title": "B"}, {"at": 2, "title": "A"}], self.clips(), FPS)
        self.assertEqual(got, [{"record": 0, "title": "A"}, {"record": 90, "title": "B"}])


class Pictures(unittest.TestCase):
    def test_a_diagram_appears_and_leaves(self):
        item = {"seconds": 4, "title": "Title", "steps": ["One", "Two"]}
        size = (480, 270)
        alpha = [int(np.asarray(graphics.draw_frame(item, t, size, CONF["graphics"]))[..., 3].max()) for t in (0, 2, 3.99)]
        self.assertEqual(alpha[1], 255)
        self.assertLess(alpha[0], 40)
        self.assertLess(alpha[2], 40)

    def test_a_panel_does_not_cover_the_corner_camera(self):
        frame = np.asarray(graphics.draw_frame({"seconds": 4, "title": "T", "steps": ["a"] * 6}, 3, (960, 540), CONF["graphics"]))
        corner = CONF["layouts"]["corner"]
        camera_left = (960 + corner["pan"] - 1080 * corner["zoom"] / 2) / 2
        self.assertEqual(int(frame[:, int(camera_left):, 3].max()), 0)

    def test_long_sums_are_nested(self):
        text = preview.either([f"between(n,{i},{i})" for i in range(600)])
        depth = most = 0
        for char in text:
            depth += (char == "(") - (char == ")")
            most = max(most, depth)
        self.assertLess(most, 15)


class Words(unittest.TestCase):
    def test_whisper_pieces_become_words(self):
        def piece(text, exact):
            return {"text": text, "t_dtw": exact, "offsets": {"from": 0, "to": 900}}
        got = transcribe.whisper_words({"transcription": [{"tokens": [
            piece("[_BEG_]", -1), piece(" I", 50), piece("'m", 80), piece(",", 120), piece(" here", 160)]}]})
        self.assertEqual(got, [word(0.0, 0.8, "I'm,"), word(1.2, 1.6, "here")])

    def test_scribe_spaces_and_sounds_are_left_out(self):
        got = transcribe.scribe_words({"words": [{"type": "word", "text": "Hi", "start": 0.1, "end": 0.3},
                                                 {"type": "spacing", "text": " ", "start": 0.3, "end": 0.4}]})
        self.assertEqual(got, [word(0.1, 0.3, "Hi")])


# --- a stand-in for Resolve, with the habits of the real one that matter here ---

class FakeItem:
    def __init__(self, start, frames, offset=0, notes=None):
        self.start, self.frames, self.offset, self.notes = start, frames, offset, notes or {}
        self.values = {}

    def GetStart(self): return self.start
    def GetEnd(self): return self.start + self.frames
    def GetLeftOffset(self): return self.offset
    def GetName(self): return "camera.mp4"
    def GetMediaPoolItem(self): return object()
    def SetProperty(self, key, value): self.values[key] = value; return True
    def GetProperty(self, key): return self.values.get(key)
    def GetMarkers(self): return self.notes


class FakeTimeline:
    def __init__(self, tracks, notes=None):
        self.tracks, self.notes = tracks, notes or {}

    def GetStartFrame(self): return 108000
    def GetMarkers(self): return self.notes
    def GetTrackCount(self, kind): return max([i for k, i in self.tracks if k == kind], default=0)
    def GetItemListInTrack(self, kind, index): return self.tracks.get((kind, index), [])


class Resolve(unittest.TestCase):
    clips = [{"source": 30, "record": 0, "frames": 60, "layout": "corner"},
             {"source": 150, "record": 60, "frames": 90, "layout": "screen"}]
    data = {"fps": FPS, "width": 1920, "height": 1080, "camera": True, "clips": clips, "graphics": [], "chapters": []}

    def tracks(self):
        items = {key: [FakeItem(108000 + c["record"], c["frames"], c["source"]) for c in self.clips]
                 for key in (("video", 1), ("video", 2), ("audio", 1))}
        items[("video", 2)].pop()   # the second clip hides the camera
        return items

    def test_a_right_timeline_passes_and_a_moved_clip_does_not(self):
        tracks = self.tracks()
        self.assertEqual(build.check(FakeTimeline(tracks), self.data, CONF["layouts"]), [])
        tracks[("audio", 1)][1].start += 1
        self.assertEqual(len(build.check(FakeTimeline(tracks), self.data, CONF["layouts"])), 1)

    def test_layouts_are_set_and_safe_to_set_twice(self):
        fake = FakeTimeline(self.tracks())
        for _ in range(2):
            self.assertEqual(build.apply_layouts(fake, self.data, CONF["layouts"]), [])
            small, = fake.GetItemListInTrack("video", 2)
        self.assertEqual(small.values["CropLeft"], 420)

    def test_a_camera_hidden_all_the_time_leaves_the_diagrams_alone(self):
        data = {**self.data, "clips": [{**c, "layout": "screen"} for c in self.clips],
                "graphics": [{"file": "graphic-01.mov", "record": 10, "frames": 30}]}
        tracks = self.tracks()
        tracks[("video", 2)] = [FakeItem(108010, 30)]
        fake = FakeTimeline(tracks)
        self.assertEqual(build.check(fake, data, CONF["layouts"]) + build.apply_layouts(fake, data, CONF["layouts"]), [])
        self.assertEqual(tracks[("video", 2)][0].values, {})

    def test_an_earlier_version_is_never_replaced(self):
        self.assertEqual(build.free_name("talk", {"talk v1", "talk v2"}), "talk v3")

    def test_notes_on_the_ruler_and_on_clips_are_found(self):
        tracks = self.tracks()
        tracks[("video", 1)][1].notes = {160: {"note": "", "name": ""}}
        tracks[("audio", 1)][1].notes = {160: {"note": "too slow", "name": ""}}
        fake = FakeTimeline(tracks, {5: {"note": "wrong word", "name": ""}, 0: {"name": "Intro", "customData": "chapter"}})
        got = markers.collect(fake, self.clips, FPS)
        self.assertEqual([(m["edit_frame"], m["note"]) for m in got], [(5, "wrong word"), (70, "too slow")])
        self.assertEqual(got[1]["recording_second"], round(160 / FPS, 2))


class Files(unittest.TestCase):
    def test_a_name_cannot_leave_the_edits_folder(self):
        from editor.project import edit_dir
        for bad in ("../x", "/tmp/x", ".hidden", "a b"):
            with self.assertRaises(EditError):
                edit_dir(bad)

    def test_cap_metadata_gives_the_offsets(self):
        from editor.media import cap_takes
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "recording-meta.json").write_text(json.dumps({"segments": [{
                "display": {"path": "d.mp4", "start_time": 1.0}, "camera": {"path": "c.mp4", "start_time": 1.25},
                "mic": {"path": "m.ogg", "start_time": 0.5}}]}))
            take = cap_takes(Path(folder))[0]
        self.assertEqual((take["camera_late"], take["voice_late"]), (0.25, -0.5))


if __name__ == "__main__":
    unittest.main()
