"""Which microphone ZeroDive opens: a plugged-in headset first (also when Windows names it the communications
microphone, or when it is plugged in while listening), resampling when a microphone refuses 16 kHz, and the
floating close button's place above the bar."""
import sys
import types

import numpy as np
import pytest

from zerodive import microphone, voice
from zerodive.app import App

HOSTS = ["MME", "Windows DirectSound", "Windows WASAPI", "Windows WDM-KS"]


@pytest.fixture(autouse=True)
def no_real_windows_defaults(monkeypatch):
    """Unit tests use their own device lists; never mix in this PC's real Core Audio defaults."""
    monkeypatch.setattr(microphone, "default_capture_names", lambda: {})


def dev(name, api, inputs=2, rate=48000.0):
    return {"name": name, "hostapi": api, "max_input_channels": inputs, "default_samplerate": rate}


# index:  0 sound mapper, 1 Realtek MME, 2 headset MME, 3 speakers (no input), 4 Realtek DirectSound,
#         5 headset DirectSound, 6 headset WASAPI, 7 Realtek WASAPI, 8 stereo mix
DEVICES = [
    dev("Microsoft Sound Mapper - Input", 0),
    dev("Microphone (Realtek(R) Audio)", 0),
    dev("Headset Microphone (Jabra Evolve2 65)", 0),
    dev("Speakers (Realtek(R) Audio)", 0, inputs=0),
    dev("Microphone (Realtek(R) Audio)", 1),
    dev("Headset Microphone (Jabra Evolve2 65)", 1),
    dev("Headset Microphone (Jabra Evolve2 65)", 2),
    dev("Microphone (Realtek(R) Audio)", 2),
    dev("Stereo Mix (Realtek(R) Audio)", 2),
]


# --- ranking ----------------------------------------------------------------------------------------
def test_a_plugged_headset_microphone_wins_over_the_builtin_one():
    order = microphone.rank(DEVICES, default_input=1, hostapis=HOSTS)
    assert order[:4] == [2, 5, 6, 1]                 # headset on MME, DirectSound, WASAPI; then the default built-in microphone
    assert 3 not in order                            # an output-only device is never opened for input
    assert order[-1] == 8                            # a stereo mix is the last resort


def test_without_a_headset_the_default_microphone_is_used_as_before():
    plain = [d for d in DEVICES if "Headset" not in d["name"]]
    order = microphone.rank(plain, default_input=1, hostapis=HOSTS)
    assert order[0] == 1 and plain[order[0]]["name"] == "Microphone (Realtek(R) Audio)"   # the system default, on MME
    assert order[-1] == plain.index(DEVICES[8])      # Stereo Mix last, even though WASAPI lists it too


def test_a_real_microphone_beats_a_stereo_mix_even_when_the_mix_is_the_default():
    order = microphone.rank(DEVICES, default_input=8, hostapis=HOSTS)
    assert order[0] == 2 and order[-1] == 8


def test_the_windows_communications_microphone_wins_even_with_a_name_no_rule_knows():
    devices = [dev("Microphone (Realtek(R) Audio)", 0), dev("Studio Mic 9000", 0), dev("Headset Microphone (Jabra)", 0)]
    assert microphone.rank(devices, 0, HOSTS, communications="Studio Mic 9000")[0] == 1
    # Windows sometimes shortens MME names at 31 characters; a prefix still matches
    devices = [dev("Microphone (Realtek(R) Audio)", 0), dev("Headset Microphone (Jabra", 0)]
    assert microphone.rank(devices, 0, HOSTS, communications="Headset Microphone (Jabra Evolve2 65)")[0] == 1
    # ... and ZERODIVE_MIC still beats even the communications microphone
    devices = [dev("Studio Mic 9000", 0), dev("Microphone (Yeti)", 0)]
    assert microphone.rank(devices, 0, HOSTS, prefer="Yeti", communications="Studio Mic 9000")[0] == 1


def test_a_chosen_microphone_name_always_wins():
    devices = DEVICES + [dev("Microphone (Yeti Nano)", 2)]
    order = microphone.rank(devices, default_input=1, hostapis=HOSTS, prefer="Yeti")
    assert order[0] == len(devices) - 1
    order = microphone.rank(devices, default_input=1, hostapis=HOSTS, prefer="Array")
    assert order[0] == 2                             # no match: the headset still comes first


def test_headset_names_it_recognizes():
    for name in ("Headset Microphone (Jabra)", "AirPods Pro", "WH-1000XM5 Hands-Free AG Audio", "Microphone (USB Audio Device)",
                 "Pixel Buds", "Logitech G733 Gaming Headset", "Soundcore Life Q30", "Shokz OpenRun"):
        assert microphone.is_headset(name), name
    for name in ("Microphone (Realtek(R) Audio)", "Microphone Array (Realtek(R) Audio)", "Stereo Mix", "Line In"):
        assert not microphone.is_headset(name), name
    assert microphone.is_microphone("Microphone Array (Realtek)") and not microphone.is_microphone("Stereo Mix (Realtek)")
    assert not microphone.is_microphone("What U Hear") and microphone.is_microphone("Headset Microphone")


def test_same_name_handles_case_spaces_and_truncated_names_only():
    assert microphone.same_name("Microphone (Realtek(R) Audio)", "microphone  (realtek(r) audio)")
    assert microphone.same_name("Microphone Array (Realtek(R) Au", "Microphone Array (Realtek(R) Audio)")     # MME cuts at 31
    assert not microphone.same_name("Microphone", "Microphone Array (Realtek(R) Audio)")                      # too short to tell
    assert not microphone.same_name("", "Microphone (Realtek(R) Audio)")


# --- opening ----------------------------------------------------------------------------------------
class FakeStream:
    def __init__(self, device, rate, callback, fail):
        self.device, self.rate, self.callback, self.fail = device, rate, callback, fail
        self.started, self.closed = False, False

    def start(self):
        if self.fail:
            raise RuntimeError("Invalid sample rate")
        self.started = True

    def close(self):
        self.closed = True


class FakeSD:
    def __init__(self, devices=None, default=1, failing=(), failing_rates=(), listing=True):
        self.devices, self.listing = devices if devices is not None else DEVICES, listing
        self.failing, self.failing_rates = set(failing), set(failing_rates)
        self.tries, self.refreshed, self.streams = [], [], []
        self.default = types.SimpleNamespace(device=[default, 0], _default_device=(default, 0))
        self.InputStream = self._input

    def _input(self, device=None, **kw):
        self.tries.append((device, kw["samplerate"]))
        assert kw["channels"] == 1 and kw["blocksize"] == voice.BLOCK and kw["dtype"] == "float32"
        fail = device in self.failing or (device, kw["samplerate"]) in self.failing_rates
        s = FakeStream(device, kw["samplerate"], kw["callback"], fail)
        self.streams.append(s)
        return s

    def query_devices(self):
        if not self.listing:
            raise RuntimeError("listing failed")
        return self.devices

    def query_hostapis(self):
        return [{"name": h} for h in HOSTS]

    def _terminate(self):
        self.refreshed.append("terminate")

    def _initialize(self):
        self.refreshed.append("initialize")


def test_opening_tries_the_headset_first_and_refreshes_the_device_list():
    sd = FakeSD(default=1)
    stream, name = microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK)
    assert sd.tries == [(2, 16000)] and stream.started and name == "Headset Microphone (Jabra Evolve2 65)"
    assert sd.refreshed == ["terminate", "initialize"]


def test_a_microphone_that_refuses_16k_opens_at_its_own_rate_with_resampling():
    sd = FakeSD(default=1, failing_rates={(2, 16000)})       # the headset refuses 16 kHz, e.g. WASAPI at 48 kHz
    stream, name = microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK)
    assert sd.tries == [(2, 16000), (2, 48000)] and stream.started and name == "Headset Microphone (Jabra Evolve2 65)"
    assert isinstance(stream.callback, microphone.Resampler)


def test_a_headset_that_will_not_open_falls_back_to_the_next_microphone():
    sd = FakeSD(default=1, failing={2, 5, 6})                # all entries of the headset cannot be opened at any rate
    stream, name = microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK)
    assert [d for d, _ in sd.tries[:7]] == [2, 2, 5, 5, 6, 6, 1] and stream.started
    assert name == "Microphone (Realtek(R) Audio)"
    assert all(s.closed for s in sd.streams[:-1])            # the ones that failed are closed again


def test_when_nothing_listed_opens_the_system_default_is_tried_last():
    sd = FakeSD(default=1, failing={2, 5, 6, 1, 0, 4, 7, 8})
    stream, name = microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK)
    assert sd.tries[-1] == (None, 16000) and stream.started and name == "default"
    sd = FakeSD(default=1, failing={2, 5, 6, 1, 0, 4, 7, 8, None})
    with pytest.raises(RuntimeError) as e:
        microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK)
    assert "Invalid sample rate" in str(e.value) and sd.streams[-1].closed


def test_without_a_device_listing_the_default_is_used():
    sd = FakeSD(listing=False)
    stream, name = microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK)
    assert sd.tries == [(None, 16000)] and name == "default" and stream.started


def test_no_refresh_while_a_speech_clip_is_playing():
    sd = FakeSD(default=1)
    microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK, refresh=False)
    assert sd.refreshed == [] and sd.tries == [(2, 16000)]


def test_the_windows_communications_microphone_is_opened_without_any_name_rule():
    devices = [dev("Microphone (Realtek(R) Audio)", 0), dev("Studio Mic 9000", 0), dev("Studio Mic 9000", 1)]
    sd = FakeSD(devices=devices, default=0)
    stream, name = microphone.open_input(sd, lambda *_: None, voice.RATE, voice.BLOCK,
                                         endpoints={"communications": "Studio Mic 9000", "console": "Microphone (Realtek(R) Audio)"})
    assert sd.tries == [(1, 16000)] and name == "Studio Mic 9000"       # MME copy of the communications microphone


# --- resampling -------------------------------------------------------------------------------------
def test_resampler_turns_a_48k_microphone_into_exact_16k_blocks():
    got = []
    r = microphone.Resampler(lambda data, *_: got.append(data[:, 0].copy()), 48000, 16000, 512)
    t = np.arange(4800) / 48000.0
    sig = np.sin(2 * np.pi * 1000 * t).astype("float32") * 0.5            # 1 kHz tone for 0.1 s
    for i in range(0, 4800, 512):
        block = np.zeros((512, 1), dtype="float32")
        piece = sig[i:i + 512]
        block[:len(piece), 0] = piece
        r(block, 512, None, None)
    assert got and all(len(b) == 512 for b in got)
    assert 3 <= len(got) <= 4                                              # 1600 samples = 3 full blocks of 512
    crossings = int(np.sum(np.diff(np.signbit(got[0]))))                   # 1 kHz over 32 ms = 64 crossings
    assert 55 <= crossings <= 70
    r8000 = microphone.Resampler(lambda data, *_: got.append(data[:, 0].copy()), 8000, 16000, 512)
    got.clear()
    r8000(np.zeros((512, 1), dtype="float32"), 512, None, None)
    assert len(got) == 1 and len(got[0]) == 512                            # 8 kHz doubles: one 512 block per 512 in


# --- Windows Core Audio helpers ---------------------------------------------------------------------
def test_without_core_audio_the_defaults_are_empty_and_watching_is_off(monkeypatch):
    monkeypatch.setattr(microphone, "_COM", False)
    assert microphone.default_capture_names() == {}
    assert microphone.capture_signature() is None
    assert microphone.unmute("anything") is False


class FakePV:
    vt = 31

    def __init__(self, name):
        self.pwszVal = name


class FakeStore:
    def __init__(self, name):
        self.name = name

    def GetValue(self, key):
        return FakePV(self.name)


class FakeVolume:
    _iid_ = "IAudioEndpointVolume-iid"

    def __init__(self, state):
        self.state = state

    # like the real IMMDevice.Activate -> raw IUnknown pointer: the caller has to ask for the volume interface
    def QueryInterface(self, cls):
        assert cls is FakeVolume
        return self

    def GetMute(self):
        return int(self.state["mute"])

    def SetMute(self, mute, context):
        self.state["mute_calls"] += 1
        if not self.state.get("stuck"):              # a hardware mute switch stays on
            self.state["mute"] = bool(mute)

    def GetMasterVolumeLevelScalar(self):
        return self.state["vol"]

    def SetMasterVolumeLevelScalar(self, level, context):
        self.state["vol"] = level


class FakeDev:
    def __init__(self, name, mute=False, vol=1.0, **extra):
        self.name, self.state = name, {"mute": mute, "vol": vol, "mute_calls": 0, **extra}

    def OpenPropertyStore(self, mode):
        return FakeStore(self.name)

    def Activate(self, iid, context, params):
        assert iid is FakeVolume._iid_
        return FakeVolume(self.state)


class FakeItems:
    def __init__(self, devs):
        self.devs = devs

    def GetCount(self):
        return len(self.devs)

    def Item(self, i):
        return self.devs[i]


class FakeEnum:
    def __init__(self, devs, defaults=None):
        self.devs, self.defaults = devs, defaults or {}

    def EnumAudioEndpoints(self, flow, mask):
        return FakeItems(self.devs)

    def GetDefaultAudioEndpoint(self, flow, role):
        if role not in self.defaults:
            raise RuntimeError("no such role")
        return self.defaults[role]


def fake_com(devs, defaults=None):
    ole32 = types.SimpleNamespace(PropVariantClear=lambda pv: None)
    return FakeEnum(devs, defaults), "friendly-name-key", None, ole32, FakeVolume, 0


def test_a_muted_microphone_endpoint_is_unmuted(monkeypatch):
    headset = FakeDev("Headset Microphone (Jabra Evolve2 65)", mute=True)
    builtin = FakeDev("Microphone (Realtek(R) Audio)", mute=False)
    monkeypatch.setattr(microphone, "_com", lambda: fake_com([builtin, headset], {2: builtin}))
    assert microphone.unmute("Headset Microphone (Jabra Evolv") is True     # MME cuts its device names at 31 characters
    assert headset.state["mute"] is False and headset.state["mute_calls"] == 1
    assert builtin.state["mute_calls"] == 0                                 # the built-in microphone is left alone
    assert microphone.unmute("Headset Microphone (Jabra Evolv") is False    # already on: nothing to do
    assert headset.state["mute_calls"] == 1


def test_a_microphone_at_zero_level_is_turned_back_up_and_a_stuck_mute_is_reported_as_not_fixed(monkeypatch):
    quiet = FakeDev("Studio Mic 9000", mute=False, vol=0.0)
    stuck = FakeDev("Headset Microphone (Jabra)", mute=True, stuck=True)
    monkeypatch.setattr(microphone, "_com", lambda: fake_com([quiet, stuck]))
    assert microphone.unmute("Studio Mic 9000") is True and quiet.state["vol"] == 1.0
    assert microphone.unmute("Headset Microphone (Jabra)") is False         # hardware mute: left as is, no exception
    assert stuck.state["mute"] is True


def test_unmute_falls_back_to_the_windows_default_when_the_name_is_unknown(monkeypatch):
    comm = FakeDev("Microphone Array (Realtek(R) Audio)", mute=True)
    console = FakeDev("Microphone (Realtek(R) Audio)", mute=True)
    monkeypatch.setattr(microphone, "_com", lambda: fake_com([comm, console], {2: comm, 0: console}))
    assert microphone.unmute("default") is True and comm.state["mute"] is False and console.state["mute"] is True
    comm.state["mute"], console.state["mute"] = True, True
    assert microphone.unmute("Some Unlisted Name") is True and comm.state["mute"] is False   # communications first
    assert microphone.unmute("") is False                                   # now on: nothing to do


# --- the Ear: opening and hot-plug switching --------------------------------------------------------
class EarStream:
    def __init__(self, log):
        self.log = log

    def start(self):
        self.log.append("start")

    def stop(self):
        self.log.append("stop")

    def close(self):
        self.log.append("close")


def make_ear(monkeypatch, log, names):
    """An Ear whose microphone opens come from `names` in turn, whose Windows signature comes from `sigs`, and
    whose Windows mute state is in `state['fix']` (True: the microphone was muted and got unmuted)."""
    order = list(names)
    state = {"opened": 0, "unmuted": [], "fix": False}

    def fake_open(sd, callback, rate, block, prefer="", refresh=True, endpoints=None):
        log.append(("open", rate, block, prefer, refresh))
        state["opened"] += 1
        return EarStream(log), order.pop(0) if len(order) > 1 else order[0]

    def fake_unmute(name=""):
        state["unmuted"].append(name)
        return state["fix"]

    monkeypatch.setitem(sys.modules, "sounddevice", types.ModuleType("sounddevice"))
    monkeypatch.setattr(voice.microphone, "open_input", fake_open)
    monkeypatch.setattr(voice.microphone, "unmute", fake_unmute)
    monkeypatch.setattr(voice, "CONFIG", {"ZERODIVE_MIC": "Jabra"})
    live = types.SimpleNamespace(want=lambda on: log.append(("live", on)))
    ear = voice.Ear(lambda *a: None, live=live)
    return ear, state


def test_the_ear_opens_the_chosen_microphone(monkeypatch):
    log = []
    ear, _ = make_ear(monkeypatch, log, ["Headset Microphone (Jabra Evolve2 65)"])
    sig = (("Microphone (Realtek(R) Audio)", "Headset Microphone (Jabra Evolve2 65)"), "Headset Microphone (Jabra Evolve2 65)")
    monkeypatch.setattr(voice.microphone, "capture_signature", lambda: sig)
    ear.open()
    assert ear.on and ear.device == "Headset Microphone (Jabra Evolve2 65)"
    assert log[0] == ("open", 16000, 512, "Jabra", True) and ear._mic_sig == sig
    assert ("live", True) in log
    ear.close()
    assert not ear.on and "stop" in log and "close" in log


def test_the_ear_unmutes_the_microphone_it_just_opened(monkeypatch):
    log = []
    ear, state = make_ear(monkeypatch, log, ["Headset Microphone (Jabra Evolv"])
    monkeypatch.setattr(voice.microphone, "capture_signature", lambda: "sig")
    state["fix"] = True                                         # Windows had this microphone muted
    ear.open()
    assert ear.on and ear.unmuted is True and state["unmuted"] == ["Headset Microphone (Jabra Evolv"]
    ear.close()
    assert ear.unmuted is True                                  # the window still has to tell the user


def test_plugging_a_headset_while_listening_switches_the_microphone_by_itself(monkeypatch):
    log = []
    ear, state = make_ear(monkeypatch, log, ["Microphone (Realtek(R) Audio)", "Headset Microphone (Jabra Evolve2 65)"])
    sigs = [("buildin", "Microphone (Realtek(R) Audio)")]
    monkeypatch.setattr(voice.microphone, "capture_signature", lambda: sigs[0])
    ear.open()
    assert ear.device == "Microphone (Realtek(R) Audio)"
    assert ear.watch() == ""                                   # nothing changed
    sigs[0] = (("Microphone (Realtek(R) Audio)", "Headset Microphone (Jabra Evolve2 65)"), "Headset Microphone (Jabra Evolve2 65)")
    assert ear.watch() == "Headset Microphone (Jabra Evolve2 65)"     # the headset was plugged in
    assert ear.on and ear.device == "Headset Microphone (Jabra Evolve2 65)" and state["opened"] == 2
    assert ear.watch() == ""                                   # the new state is remembered
    ear.close()


def test_watch_unmutes_the_microphone_when_windows_muted_it_while_listening(monkeypatch):
    log = []
    ear, state = make_ear(monkeypatch, log, ["Headset Microphone (Jabra Evolv"])
    monkeypatch.setattr(voice.microphone, "capture_signature", lambda: "sig")
    ear.open()
    assert ear.unmuted is False
    state["fix"] = True                                         # the headset's mute switch was pressed, or Sound settings
    assert ear.watch() == "" and ear.unmuted is True and state["unmuted"][-1] == "Headset Microphone (Jabra Evolv"
    assert state["opened"] == 1                                 # no need to reopen the stream to unmute
    state["fix"] = False
    assert ear.watch() == "" and ear.unmuted is False
    ear.close()


def test_watch_waits_while_a_speech_clip_is_playing_and_when_core_audio_is_missing(monkeypatch):
    log = []
    ear, state = make_ear(monkeypatch, log, ["Microphone (Realtek(R) Audio)", "Headset Microphone (Jabra)"])
    sigs = ["a"]
    monkeypatch.setattr(voice.microphone, "capture_signature", lambda: sigs[0])
    ear.open()
    sigs[0] = "b"
    monkeypatch.setattr(voice, "_PLAYING", 1)
    assert ear.watch() == "" and state["opened"] == 1          # PortAudio must not be re-initialized mid-sentence
    monkeypatch.setattr(voice, "_PLAYING", 0)
    assert ear.watch() == "Headset Microphone (Jabra)" and state["opened"] == 2
    monkeypatch.setattr(voice.microphone, "capture_signature", lambda: None)
    sigs[0] = "c"
    assert ear.watch() == ""                                   # no Windows Core Audio: no hot-plug
    ear.close()
    assert ear.watch() == "" and ear.on is False


# --- the close button inside the bar's right end ----------------------------------------------------
def test_the_close_button_fits_quietly_inside_the_bars_right_end():
    from zerodive import app as app_module
    app = App.__new__(App)
    app.unit, app.x, app.y, app.wide, app.high = 2.25, 1000, 300, 676, 81
    px = lambda n: round(n * app.unit)
    cx, cy = App._close_at(app)
    half = px(App.CLOSE_SIZE) / 2
    # inside the bar silhouette, centred vertically like the other icons, in the rightmost reserved units
    assert app.x + app.wide - px(App.CLOSE_RESERVE) < cx - half < cx + half <= app.x + app.wide
    assert app.y <= cy - half and cy + half <= app.y + app.high
    assert abs(cy - (app.y + app.high / 2)) <= px(1.5)
    assert App.CLOSE_RESERVE >= App.CLOSE_SIZE + 8              # the slot leaves room for the plate and a gap
    # the bar stays one plain pill: no protrusion radius or edge colour is left to paint a bump
    assert not hasattr(App, "CLOSE_R") and not hasattr(App, "CLOSE_EDGE")
    # a quiet grey X at rest; soft red on the grey hover plate when pointed at
    assert app_module.DIM == "#d2d2d2" and app_module.CLOSE_HOVER == "#ffb4b4" and app_module.CLOSE_PLATE == "#6b6b6b"
    red = app_module.CLOSE_HOVER.lstrip("#")
    rr, gg, bb = (int(red[i:i + 2], 16) for i in (0, 2, 4))
    assert len(red) == 6 and rr >= 220 and rr > gg * 1.25 and rr > bb * 1.25
