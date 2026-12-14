import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance
from tests.test_integrated_mixer import Param


class FakeEnvelope:
    def __init__(self):
        self.steps = []

    def insert_step(self, start_time, duration, value):
        self.steps.append((start_time, duration, value))


class FakeClip:
    def __init__(self, name="Clip", is_audio=True):
        self.name = name
        self.length = 16.0
        self.is_audio_clip = is_audio
        self.is_midi_clip = not is_audio
        self.looping = True
        self.loop_start = 0.0
        self.loop_end = 16.0
        self.start_marker = 0.0
        self.end_marker = 16.0
        self.muted = False
        self.color_index = 1
        self.pitch_coarse = 0
        self.pitch_fine = 0.0
        self.gain = 0.4
        self.gain_display_string = "0.0 dB"
        self.warping = True
        self.warp_mode = 4
        self.file_path = "/tmp/test.wav"
        self.envelopes = {}
        self.cleared_all = False

    def automation_envelope(self, param):
        return self.envelopes.get(id(param))

    def create_automation_envelope(self, param):
        env = FakeEnvelope()
        self.envelopes[id(param)] = env
        return env

    def clear_envelope(self, param):
        self.envelopes.pop(id(param), None)

    def clear_all_envelopes(self):
        self.envelopes.clear()
        self.cleared_all = True


@pytest.fixture
def env():
    rs = _load_script_module()
    inst = make_instance(rs)
    cutoff = Param(0.5, 0.0, 1.0)
    cutoff.name = "Frequency"
    cutoff.is_quantized = False
    cutoff.str_for_value = lambda v: "%s Hz" % (v * 1000.0)
    vol = Param(0.85, 0.0, 1.0)
    vol.name = "Track Volume"
    vol.is_quantized = False
    pan = Param(0.0, -1.0, 1.0)
    pan.name = "Track Panning"
    pan.is_quantized = False
    send0 = Param(0.0, 0.0, 1.0)
    send0.name = "A-Reverb"
    send0.is_quantized = False

    dev = types.SimpleNamespace(name="Auto Filter", class_name="AutoFilter", parameters=[cutoff], can_have_chains=False)
    clip = FakeClip("Vocal", is_audio=True)
    slot = types.SimpleNamespace(has_clip=True, clip=clip)

    class FakeTrack:
        def __init__(self, name, devices, slots=()):
            self.name = name
            self.devices = list(devices)
            self.clip_slots = list(slots)
            self.arrangement_clips = []
            self.mixer_device = types.SimpleNamespace(volume=vol, panning=pan, sends=[send0])

        def delete_device(self, idx):
            del self.devices[idx]

    track = FakeTrack("1-Audio", [dev], [slot])
    ret = FakeTrack("A-Reverb", [])
    master = FakeTrack("Main", [types.SimpleNamespace(name="Limiter", class_name="Limiter", parameters=[], can_have_chains=False)])

    fired = []
    scene0 = types.SimpleNamespace(name="Intro", fire=lambda: fired.append(0))
    scene1 = types.SimpleNamespace(name="Drop", fire=lambda: fired.append(1))

    undo_state = {"can_undo": True, "can_redo": False, "undone": 0, "redone": 0}

    def do_undo():
        undo_state["undone"] += 1
        undo_state["can_redo"] = True

    def do_redo():
        undo_state["redone"] += 1

    song = types.SimpleNamespace(
        tracks=[track],
        return_tracks=[ret],
        master_track=master,
        scenes=[scene0, scene1],
        view=types.SimpleNamespace(selected_track=track),
        file_path="",
        can_undo=True,
        can_redo=True,
        undo=do_undo,
        redo=do_redo,
    )

    def create_return():
        song.return_tracks.append(FakeTrack("Return", []))

    song.create_return_track = create_return
    inst._song = song
    return rs, inst, song, track, ret, master, clip, cutoff, fired, undo_state


def test_load_browser_item_supports_master_and_return(env):
    rs, inst, song, track, ret, master, clip, cutoff, fired, undo_state = env
    item = types.SimpleNamespace(name="EQ Eight", uri="query:AudioFx#EQ%20Eight", is_loadable=True)

    def load_item(it):
        song.view.selected_track.devices.append(
            types.SimpleNamespace(name=it.name, class_name="Eq8", parameters=[], can_have_chains=False)
        )

    inst.application = lambda: types.SimpleNamespace(browser=types.SimpleNamespace(load_item=load_item))
    inst._find_browser_item_by_uri = lambda browser, uri: item

    op_master = inst._load_browser_item(0, item.uri, track_type="master")
    res_m = op_master.poll()
    assert res_m["loaded"] is True
    assert res_m["track_type"] == "master"
    assert res_m["new_devices"] == ["EQ Eight"]
    op_master.close()
    assert song.view.selected_track is track

    op_ret = inst._load_browser_item(0, item.uri, track_type="return")
    res_r = op_ret.poll()
    assert res_r["track_type"] == "return"
    assert res_r["new_devices"] == ["EQ Eight"]
    op_ret.close()


def test_fire_scene(env):
    rs, inst, song, track, ret, master, clip, cutoff, fired, undo_state = env
    res = inst._cmd_fire_scene({"scene_index": 1})
    assert res["fired"] is True
    assert res["name"] == "Drop"
    assert fired == [1]


def test_get_and_edit_audio_clip_properties(env):
    rs, inst, song, track, ret, master, clip, cutoff, fired, undo_state = env
    props = inst._cmd_get_clip_properties({"track_index": 0, "clip_index": 0})
    assert props["pitch_coarse"] == 0 and props["gain"] == 0.4
    updated = inst._cmd_edit_clip({
        "track_index": 0, "clip_index": 0,
        "pitch_coarse": -3, "pitch_fine": 12.5, "gain": 0.65,
        "loop_start": 4.0, "loop_end": 12.0, "warp_mode": 6,
    })
    assert updated["pitch_coarse"] == -3
    assert updated["pitch_fine"] == 12.5
    assert updated["gain"] == 0.65
    assert updated["loop_start"] == 4.0 and updated["loop_end"] == 12.0
    assert updated["warp_mode"] == 6

    clip.is_audio_clip = False
    with pytest.raises(ValueError, match="Audio clip properties"):
        inst._cmd_edit_clip({"track_index": 0, "clip_index": 0, "pitch_coarse": 2})


def test_set_and_clear_clip_automation_steps_and_ramps(env):
    rs, inst, song, track, ret, master, clip, cutoff, fired, undo_state = env
    res = inst._cmd_set_clip_automation({
        "track_index": 0, "clip_index": 0,
        "device_index": 0, "parameter_index": 0,
        "points": [{"time": 0.0, "value": 0.2}, {"time": 4.0, "value": 0.8}],
        "resolution": 1.0,
    })
    assert res["steps_written"] == 4
    steps = clip.envelopes[id(cutoff)].steps
    assert len(steps) == 4
    assert abs(steps[0][2] - 0.2) < 1e-6 and abs(steps[-1][2] - 0.65) < 1e-6

    # Mixer automation (volume)
    res_vol = inst._cmd_set_clip_automation({
        "track_index": 0, "clip_index": 0,
        "mixer_param": "volume",
        "steps": [{"start_time": 0.0, "duration": 2.0, "value": 0.5}],
    })
    assert res_vol["parameter_name"] == "Track Volume"
    assert res_vol["steps_written"] == 1

    clr = inst._cmd_clear_clip_automation({
        "track_index": 0, "clip_index": 0,
        "device_index": 0, "parameter_index": 0,
    })
    assert clr["cleared"] is True
    assert id(cutoff) not in clip.envelopes

    clr_all = inst._cmd_clear_clip_automation({
        "track_index": 0, "clip_index": 0, "clear_all": True,
    })
    assert clr_all["cleared_all"] is True and clip.cleared_all is True


def test_delete_device_create_return_and_undo_redo(env):
    rs, inst, song, track, ret, master, clip, cutoff, fired, undo_state = env
    res_rt = inst._cmd_create_return_track({"name": "C-Shimmer"})
    assert res_rt["track_type"] == "return"
    assert res_rt["track_index"] == 1
    assert song.return_tracks[1].name == "C-Shimmer"

    res_del = inst._cmd_delete_device({"track_type": "master", "track_index": 0, "device_index": 0})
    assert res_del["deleted"] is True and res_del["device_name"] == "Limiter"
    assert len(master.devices) == 0

    res_u = inst._cmd_undo({})
    assert res_u["undone"] is True and undo_state["undone"] == 1
    res_r = inst._cmd_redo({})
    assert res_r["redone"] is True and undo_state["redone"] == 1
