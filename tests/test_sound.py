"""Effects, music, the mix and the voice. Tests that need ffmpeg are skipped where it is missing."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from editor import cut, effects, layers, mix, music, sound, timeline, voice
from editor.project import EMPTY_EDIT, EditError, settings, write_json

FPS, RATE = 30, 48000
PER_FRAME = RATE // FPS
FFMPEG = unittest.skipUnless(shutil.which("ffmpeg") and os.environ.get("VAE_MEDIA_TESTS"), "set VAE_MEDIA_TESTS=1 to run tests with ffmpeg")


def speech(seconds, spoken, level=-20.0, seed=1):
    """Noise that swells like syllables where somebody "speaks", and near silence elsewhere. One channel."""
    chance = np.random.default_rng(seed)
    t = np.arange(round(seconds * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 20)) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t))
    on = np.zeros(len(t))
    for a, b in spoken:
        on[round(a * RATE):round(b * RATE)] = 1
    tone *= mix.gain(level) / np.sqrt((tone ** 2).mean())
    return (tone * on + chance.standard_normal(len(t)) * 1e-4)[:, None].astype(np.float32)


class Edit(unittest.TestCase):
    """An edit of 20 seconds: the recording has 30, and seconds 10 to 20 are cut."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.media = self.folder / "media"
        self.media.mkdir()
        write_json(self.folder / "project.json", {"name": "t", "fps": FPS, "width": 1920, "height": 1080, "frames": 900, "camera": True, "takes": [
            {"name": "main", "extra": False, "start": 0, "frames": 900, "active": [0, 0, 1920, 1080], "cursor": "cursor-0.json"}]})
        write_json(self.folder / "cut.json", {"keeps": [[0, 300], [600, 900]]})
        write_json(self.media / "cursor-0.json", {"moves": [], "clicks": [{"t": t, "x": 0.5, "y": 0.5} for t in (4.0, 4.2, 15.0, 22.0, 25.0)]})
        mix.save(self.media / "voice.wav", [speech(30, [(0, 5), (20, 30)], -17)])
        self.edit({})

    def edit(self, changes):
        write_json(self.folder / "edit.json", {**EMPTY_EDIT, **changes})

    def layer(self, step, items, **more):
        for item in items:
            (self.media / item["file"]).touch()
        layers.write(self.folder, step, items, **more)

    def run_sound(self):
        with mock.patch.object(sound, "load", lambda name: (self.folder, json.loads((self.folder / "project.json").read_text()))), \
                mock.patch("builtins.print") as said:
            code = sound.run("t")
        self.said = "\n".join(str(c.args[0]) for c in said.call_args_list)
        self.assertEqual(code, 0, self.said)
        items = layers.read(self.folder, ["sound"])["items"]
        return {track: [i for i in items if i["track"] == track] for track in ("system", "sounds", "music")}

    def plan(self, items=()):
        clips = layers.clips(self.folder)
        return {"fps": FPS, "frames": sum(c["frames"] for c in clips), "clips": clips, "layers": list(items)}


class Effects(unittest.TestCase):
    def test_every_effect_is_the_same_each_time_and_starts_and_ends_in_silence(self):
        for name in effects.NAMES:
            first, second = effects.make(name), effects.make(name)
            np.testing.assert_array_equal(first, second)
            self.assertEqual(first.shape[1], 2)
            self.assertLess(np.abs(first[[0, -1]]).max(), 1e-3, name)
            self.assertLess(len(first) / RATE, 2)

    def test_no_effect_is_loud_or_sharp(self):
        for name in effects.NAMES:
            ready = effects.at_level(effects.make(name), -22)
            self.assertLessEqual(mix.loudest(ready), -21.9, name)
            self.assertLessEqual(20 * np.log10(np.abs(ready).max()), effects.HIGHEST + 0.01, name)

    def test_each_effect_starts_at_once(self):
        for name in effects.NAMES:
            level = np.abs(effects.make(name)).max(axis=1)
            self.assertLess(np.argmax(level > 0.1 * level.max()) / RATE, 0.06, name)


class Music(unittest.TestCase):
    def test_a_piece_is_the_same_each_time_and_closes_without_a_jump(self):
        for mood in music.MOODS:
            piece = music.compose(mood)
            np.testing.assert_array_equal(piece, music.compose(mood))
            joint = np.abs(np.diff(np.concatenate([piece[-200:], piece[:200]]), axis=0)).max()
            self.assertLess(joint, np.abs(np.diff(piece, axis=0)).max(), mood)
            self.assertGreater(len(piece) / RATE, 30)

    def test_own_music_that_is_too_short_goes_round_without_a_hole(self):
        t = np.arange(4 * RATE) / RATE
        samples = np.stack([np.sin(2 * np.pi * 220 * t)] * 2, axis=1).astype(np.float32)
        join = RATE
        out = music.play(samples, join, 0, 9 * RATE)
        np.testing.assert_array_equal(out[:3 * RATE], samples[:3 * RATE])
        self.assertLess(np.abs(np.diff(out, axis=0)).max(), 1.6 * np.abs(np.diff(samples, axis=0)).max())
        level = np.sqrt((out.reshape(90, -1) ** 2).mean(axis=1))
        self.assertGreater(level.min(), 0.6 * level.max())
        np.testing.assert_array_equal(music.play(samples, join, 5000, 200000), out[5000:200000])

    def test_an_unknown_mood_is_named(self):
        with self.assertRaisesRegex(EditError, "angry"):
            music.get({"mood": "angry"}, Path("/nowhere"), 5)


class Loudness(unittest.TestCase):
    def test_a_known_tone_has_the_known_loudness(self):
        # The standard: 997 Hz at full scale on one channel is -3.01 LUFS.
        t = np.arange(5 * RATE) / RATE
        tone = np.sin(2 * np.pi * 997 * t)[:, None]
        self.assertAlmostEqual(mix.loudness(tone), -3.01, delta=0.05)
        self.assertAlmostEqual(mix.loudness(mix.stereo(tone.astype(np.float32))), -3.01, delta=0.05)

    def test_a_pause_does_not_count(self):
        t = np.arange(5 * RATE) / RATE
        tone = 0.1 * np.sin(2 * np.pi * 997 * t)[:, None]
        self.assertAlmostEqual(mix.loudness(np.concatenate([tone, np.zeros((10 * RATE, 1))])), mix.loudness(tone), delta=0.5)


class Placing(Edit):
    def test_an_effect_lands_on_the_first_frame_of_what_it_belongs_to(self):
        self.edit({"graphics": [{"at": 22, "seconds": 3, "steps": ["a"]}], "zooms": [{"start": 3, "end": 8}], "chapters": [{"at": 25, "title": "B"}],
                   "hook": {"start": 0, "end": 2}})
        self.layer("motion", [{"track": "zoom", "file": "zoom-01.mp4", "record": 90, "frames": 150, "space": "screen"}])
        self.layer("chapters", [{"track": "chapters", "file": "chapter-01.mov", "record": 450, "frames": 100}])
        self.layer("hook", [{"track": "hook", "file": "hook.mp4", "record": 0, "frames": 60}], scenes=[0, 40])
        got = self.run_sound()["sounds"]
        #                      the second scene, zoom, a click in the zoom, diagram, chapter card
        self.assertEqual([i["record"] for i in got], [40, 90, 120, 360, 450])
        for item in got:
            self.assertEqual(len(mix.read(self.media / item["file"])), item["frames"] * PER_FRAME)

    def test_two_effects_are_never_closer_than_a_third_of_a_second(self):
        found = [{"record": r, "kind": k, "sound": "pop"} for r, k in ((100, "zoom"), (104, "chapter"), (112, "diagram"), (120, "click"), (150, "click"), (152, "layout"))]
        got = sound.choose(found, FPS)
        self.assertEqual([(e["record"], e["kind"]) for e in got], [(104, "chapter"), (152, "layout")])
        many = [{"record": r, "kind": k, "sound": "pop"} for r in range(0, 900, 7) for k in sound.ORDER]
        records = [e["record"] for e in sound.choose(many, FPS)]
        self.assertGreaterEqual(min(b - a for a, b in zip(records, records[1:])), sound.NEAR * FPS)

    def test_a_click_outside_a_zoom_and_a_click_that_was_cut_stay_silent(self):
        self.assertEqual(self.run_sound()["sounds"], [])

    def test_a_wish_wins_and_none_takes_an_effect_away(self):
        self.edit({"graphics": [{"at": 2, "seconds": 3, "steps": ["a"]}, {"at": 6, "seconds": 3, "steps": ["a"]}],
                   "sounds": [{"at": 2.1, "sound": "chime"}, {"at": 6, "sound": "none"}]})
        self.assertEqual([i["record"] for i in self.run_sound()["sounds"]], [63])
        self.assertIn("chime", self.said)

    def test_a_long_effect_ends_before_the_next_one(self):
        self.edit({"sounds": [{"at": 2, "sound": "chime"}, {"at": 2.5, "sound": "pop"}]})
        first, second = self.run_sound()["sounds"]
        self.assertEqual(first["record"] + first["frames"], second["record"])
        self.assertLess(np.abs(mix.read(self.media / first["file"])[-3:]).max(), 1e-3)

    def test_no_effect_starts_when_the_video_is_over(self):
        self.edit({"graphics": [{"at": 29.8, "seconds": 0.2, "steps": ["a"]}]})
        self.assertEqual(self.run_sound()["sounds"], [])

    def test_a_sound_nobody_knows_is_named(self):
        self.edit({"sounds": [{"at": 2, "sound": "boom"}]})
        with self.assertRaisesRegex(EditError, "boom"):
            self.run_sound()

    def test_a_changed_edit_asks_for_the_sound_again(self):
        self.run_sound()
        self.edit({"sounds": [{"at": 2, "sound": "pop"}]})
        with self.assertRaisesRegex(EditError, "bin/vae sound"):
            layers.read(self.folder, ["sound"])


class Under(Edit):
    def music(self):
        self.edit({"music": [{"start": 0, "end": 24, "mood": "calm"}]})
        item, = self.run_sound()["music"]
        self.assertEqual((item["record"], item["frames"]), (0, 420))
        return mix.read(self.media / item["file"])

    def test_music_goes_down_under_the_voice_and_ends_with_its_part(self):
        samples = self.music()
        conf = settings()["sound"]
        talk, alone = mix.loudness(samples[1 * RATE:4 * RATE]), mix.loudness(samples[int(6.8 * RATE):int(9.2 * RATE)])
        self.assertAlmostEqual(talk, conf["music_db"] + mix.loudness(mix.read(self.media / "voice.wav")) - settings()["voice_lufs"], delta=2.5)
        self.assertAlmostEqual(alone - talk, conf["music_db_alone"] - conf["music_db"], delta=3)
        self.assertLess(np.abs(samples[-50:]).max(), 1e-3)
        self.assertGreater(np.abs(samples[-RATE:-RATE // 2]).max(), 1e-3)

    def test_the_voice_stays_far_in_front(self):
        samples, spoken = self.music(), mix.read(self.media / "voice.wav")
        self.assertGreater(mix.loudness(spoken[RATE:4 * RATE]) - mix.loudness(samples[RATE:4 * RATE]), 12)

    def test_the_hook_gets_music_by_itself_and_none_keeps_it_silent(self):
        self.edit({"hook": {"start": 0, "end": 8}})
        self.layer("hook", [{"track": "hook", "file": "hook.mp4", "record": 0, "frames": 240}], scenes=[])
        self.assertEqual([(i["record"], i["frames"]) for i in self.run_sound()["music"]], [(0, 240)])
        self.edit({"hook": {"start": 0, "end": 8}, "music": [{"start": 0, "end": 8, "mood": "none"}]})
        self.assertEqual(self.run_sound()["music"], [])

    def test_two_pieces_at_the_same_time_are_refused(self):
        self.edit({"music": [{"start": 0, "end": 8}, {"start": 7, "end": 9}]})
        with self.assertRaisesRegex(EditError, "same time"):
            self.run_sound()

    def test_the_computer_follows_the_cut_and_goes_down_when_somebody_speaks(self):
        t = np.arange(30 * RATE) / RATE
        mix.save(self.media / "system.wav", [np.stack([0.02 * np.sin(2 * np.pi * 500 * t)] * 2, axis=1)])
        self.edit({"system_sound": [{"start": 6, "end": 24}]})
        item, = self.run_sound()["system"]
        self.assertEqual((item["record"], item["frames"]), (180, 240))      # 4 seconds before the cut, 4 after it
        samples = mix.read(self.media / item["file"])
        alone, under = mix.loudness(samples[RATE:3 * RATE]), mix.loudness(samples[5 * RATE:7 * RATE])
        self.assertAlmostEqual(alone - under, sound.SYSTEM_UNDER - sound.SYSTEM_LOWER, delta=1.5)

    def test_the_computer_is_there_at_once_when_the_voice_stops(self):
        t = np.arange(30 * RATE) / RATE
        mix.save(self.media / "system.wav", [0.02 * np.sin(2 * np.pi * 500 * t)[:, None]])
        self.edit({"system_sound": [{"start": 5.2, "end": 8}]})
        samples = mix.read(self.media / self.run_sound()["system"][0]["file"])
        self.assertAlmostEqual(mix.loudest(samples[round(0.15 * RATE):round(0.4 * RATE)]), mix.loudest(samples[RATE:2 * RATE]), delta=1)

    def test_the_music_goes_down_for_the_computer(self):
        t = np.arange(30 * RATE) / RATE
        mix.save(self.media / "system.wav", [0.02 * np.sin(2 * np.pi * 500 * t)[:, None]])
        levels = []
        for computer in ([], [{"start": 6, "end": 9.5}]):
            self.edit({"music": [{"start": 0, "end": 24}], "system_sound": computer})
            item, = self.run_sound()["music"]
            levels.append(mix.loudness(mix.read(self.media / item["file"])[7 * RATE:9 * RATE]))
        self.assertGreater(levels[0], levels[1] + 5)

    def test_a_missing_computer_sound_is_explained(self):
        self.edit({"system_sound": [{"start": 6, "end": 9}]})
        with self.assertRaisesRegex(EditError, "--system"):
            self.run_sound()


class Cut(unittest.TestCase):
    def test_the_computer_may_speak_while_nobody_else_does(self):
        db = np.full(2000, -65.0)
        db[100:300] = -20
        words = [{"start": 1.0, "end": 3.0, "word": "listen"}]
        conf = {**settings()["cut"]}
        without = cut.plan(db, words, [], conf, frames=600, fps=FPS)
        got = cut.plan(db, words, [], conf, frames=600, fps=FPS, system=[(5, 9)])
        self.assertEqual(got["keeps"], [*without["keeps"], [150, 270]])


class Mix(Edit):
    def write(self, items=()):
        target = self.folder / "mix.wav"
        count = mix.write(self.folder, self.plan(items), target)
        return count, mix.read(target)

    def test_the_mix_is_exactly_as_long_as_the_picture(self):
        write_json(self.folder / "cut.json", {"keeps": [[0, 317], [600, 877]]})
        count, samples = self.write()
        self.assertEqual((count, samples.shape), (594 * PER_FRAME, (594 * PER_FRAME, 2)))

    def test_the_voice_is_as_loud_as_before(self):
        _, samples = self.write()
        self.assertAlmostEqual(mix.loudness(samples), mix.loudness(mix.read(self.media / "voice.wav")), delta=0.3)

    def test_a_cut_does_not_click_and_a_mere_change_of_layout_leaves_no_dip(self):
        t = np.arange(30 * RATE) / RATE
        mix.save(self.media / "voice.wav", [(0.3 * np.sin(2 * np.pi * 100.7 * t))[:, None]])
        write_json(self.folder / "cut.json", {"keeps": [[0, 301], [605, 900]]})
        self.edit({"layouts": [{"start": 3, "end": 6, "layout": "camera"}]})
        _, samples = self.write()
        self.assertLess(np.abs(np.diff(samples, axis=0)).max(), 0.3 * 2 * np.pi * 100.7 / RATE * 1.1 + 0.3 / mix.EDGE)
        joint = samples[int(2.98 * RATE):int(3.02 * RATE), 0]
        source = mix.stereo(mix.read(self.media / "voice.wav", int(2.98 * RATE), len(joint)))[:, 0]
        np.testing.assert_allclose(joint, source, atol=2e-4)

    def test_too_much_at_once_is_turned_down_and_not_cut_off(self):
        t = np.arange(4 * RATE) / RATE
        mix.save(self.media / "sound-01.wav", [np.stack([0.95 * np.sin(2 * np.pi * 300 * t)] * 2, axis=1)])
        mix.save(self.media / "music-01.wav", [np.stack([0.9 * np.sin(2 * np.pi * 300 * t)] * 2, axis=1)])
        _, samples = self.write([{"track": k, "file": f, "record": 60, "frames": 120} for k, f in (("sounds", "sound-01.wav"), ("music", "music-01.wav"))])
        self.assertLessEqual(np.abs(samples).max(), mix.CEILING + 1e-3)
        part = samples[3 * RATE:4 * RATE, 0]
        spectrum = np.abs(np.fft.rfft(part * np.hanning(len(part))))
        self.assertLess(spectrum[850:950].max(), 0.02 * spectrum[290:310].max())    # no third harmonic: nothing was cut off

    def test_a_layer_can_start_inside_its_file(self):
        ramp = np.repeat(np.linspace(0, 0.5, 300 * PER_FRAME)[:, None], 2, axis=1)
        mix.save(self.media / "voice.wav", [np.zeros((30 * RATE, 1))])
        mix.save(self.media / "music-01.wav", [ramp])
        _, samples = self.write([{"track": "music", "file": "music-01.wav", "record": 290, "frames": 40, "offset": 100}])
        self.assertAlmostEqual(float(samples[290 * PER_FRAME, 0]), float(ramp[100 * PER_FRAME, 0]), places=3)
        self.assertAlmostEqual(float(samples[329 * PER_FRAME, 1]), float(ramp[139 * PER_FRAME, 1]), places=3)
        self.assertEqual(float(np.abs(samples[330 * PER_FRAME:]).max()), 0)

    def test_the_timeline_file_has_a_track_for_each_kind_of_sound(self):
        items = [{"track": "music", "file": "music-01.wav", "record": 0, "frames": 90}, {"track": "sounds", "file": "sound-01.wav", "record": 30, "frames": 5}]
        plan = {**self.plan(items), "source_frames": 900, "camera": False, "graphics": []}
        tracks = timeline.otio("t", plan, self.media, settings()["layouts"])["tracks"]["children"]
        self.assertEqual([t["name"] for t in tracks], ["Screen", "Voice", "Sounds", "Music"])
        gap, clip = tracks[2]["children"]
        self.assertEqual((gap["source_range"]["duration"]["value"], clip["source_range"]["duration"]["value"]), (30 * PER_FRAME, 5 * PER_FRAME))


class Ride(unittest.TestCase):
    def test_a_quiet_sentence_comes_up_a_loud_one_goes_down_and_a_pause_does_not_come_up(self):
        db = np.full(3000, -60.0)
        db[100:900], db[1100:1900], db[2100:2900] = -20, -32, -20
        out = db + voice.ride(db, 6)
        self.assertLess(abs(out[1500] - out[500]), 3)
        self.assertLess(out[1000], -50)

    def test_the_volume_opens_before_the_word(self):
        db = np.full(1000, -60.0)
        db[500:800] = -20
        volume = voice.ride(db, 14)
        self.assertAlmostEqual(volume[494], volume[600], delta=1)
        self.assertLess(volume[300], volume[600] - 10)

    def test_silence_has_no_volume_to_ride(self):
        self.assertEqual(np.abs(voice.ride(np.full(500, -120.0), 6)).max(), 0)


class Voice(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        chance = np.random.default_rng(3)
        spoken = np.concatenate([speech(10, [(1, 4), (5.5, 9)], -30), speech(10, [(1, 4), (5.5, 9)], -36, 2)])
        spoken[:, 0] += np.concatenate([np.full(10 * RATE, 0.0015), np.full(10 * RATE, 0.006)]) * chance.standard_normal(20 * RATE)
        for at in (2.5, 12.5, 18.5):      # a clap, to see that nothing moves
            spoken[round(at * RATE):round(at * RATE) + 240, 0] += 0.25 * chance.standard_normal(240)
        self.raw = self.folder / "voice-raw.wav"
        mix.save(self.raw, [spoken])
        self.samples = 20 * RATE

    @FFMPEG
    def test_the_voice_gets_its_loudness_and_keeps_its_length_and_place(self):
        target = self.folder / "voice.wav"
        loud, peak = voice.clean(self.raw, target, samples=self.samples, lufs=-14, strong=[(10, 20)])
        after = mix.read(target)
        self.assertEqual(len(after), self.samples)
        self.assertAlmostEqual(mix.loudness(after), -14, delta=1)
        self.assertAlmostEqual(loud, mix.loudness(after), delta=0.2)
        self.assertLess(peak, -1)
        before, after = mix.read(self.raw)[:, 0], after[:, 0]
        for clap in (2.5, 12.5, 18.5):
            start, stop = round((clap - 0.1) * RATE), round((clap + 0.1) * RATE)
            highs = [np.diff(s[start:stop], 2) for s in (before, after)]       # the clap has highs, the voice has not
            fit = np.fft.irfft(np.fft.rfft(highs[1], 2 ** 15) * np.conj(np.fft.rfft(highs[0], 2 ** 15)))
            shift = (int(np.argmax(fit)) + 2 ** 14) % 2 ** 15 - 2 ** 14
            self.assertLess(abs(shift), 24, "the voice moved")

    @FFMPEG
    def test_strong_takes_out_more_noise(self):
        def noise(strong):
            voice.clean(self.raw, self.folder / "v.wav", samples=self.samples, lufs=-14, strong=strong, parts=[(0, 10), (10, 20)])
            db = mix.levels(self.folder / "v.wav", 10, 20)
            return np.percentile(db, 90) - np.percentile(db, 5)
        raw = mix.levels(self.raw, 10, 20)
        light, strong = noise([]), noise([(10, 20)])
        self.assertGreater(light, np.percentile(raw, 90) - np.percentile(raw, 5) + 6)
        self.assertGreater(strong, light + 6)

    def test_without_a_key_auphonic_is_not_asked(self):
        with mock.patch.dict(os.environ, {"AUPHONIC_API_KEY": ""}), self.assertRaisesRegex(EditError, "AUPHONIC_API_KEY"):
            voice.auphonic(self.raw, self.folder / "v.wav", samples=self.samples, lufs=-14)

    @FFMPEG
    def test_auphonic_gets_the_voice_and_its_answer_becomes_the_voice(self):
        """Against a stand-in on this computer. The real service was not used."""
        calls, answer = [], mix.read(self.raw)
        result = self.folder / "result.wav"
        mix.save(result, [answer * 2])

        class Service(BaseHTTPRequestHandler):
            def reply(self, data, kind="application/json"):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                calls.append((self.path, self.headers.get("Authorization"), body))
                self.reply(json.dumps({"data": {"uuid": "abc"}}).encode())

            def do_GET(self):
                calls.append((self.path, self.headers.get("Authorization"), b""))
                if self.path == "/moved":
                    self.reply(result.read_bytes(), "audio/wav")
                elif self.path == "/file":
                    self.send_response(302)
                    self.send_header("Location", "/moved")
                    self.end_headers()
                else:
                    polls = sum(path == self.path for path, _, _ in calls)
                    self.reply(json.dumps({"data": {"status": 3 if polls > 1 else 4, "output_files": [{"download_url": f"{base}/file"}]}}).encode())

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Service)
        base = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with mock.patch.object(voice, "AUPHONIC", base), mock.patch.dict(os.environ, {"AUPHONIC_API_KEY": "secret"}), mock.patch("builtins.print") as said:
            loud, _ = voice.auphonic(self.raw, self.folder / "v.wav", samples=self.samples, lufs=-14, wait=0)
        self.assertAlmostEqual(loud, -14, delta=1)
        self.assertEqual(len(mix.read(self.folder / "v.wav")), self.samples)
        self.assertEqual([path for path, _, _ in calls], ["/productions.json", "/production/abc/upload.json", "/production/abc/start.json",
                                                         "/production/abc.json", "/production/abc.json", "/file", "/moved"])
        self.assertIn(b"fLaC", calls[1][2])
        self.assertEqual(calls[0][1], "bearer secret")
        self.assertIsNone(calls[-1][1], "the key went to another address")
        self.assertNotIn("secret", str(said.call_args_list))


if __name__ == "__main__":
    unittest.main()
