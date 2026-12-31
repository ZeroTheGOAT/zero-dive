"""Which microphone ZeroDive listens to.

A plugged-in headset should win over the built-in microphone of the laptop or PC, even when Windows keeps the
built-in one as its default recording device, and even when the headset is plugged in while ZeroDive is already
listening. Four things work together:

- `rank` orders the input devices: ZERODIVE_MIC, the Windows default *communications* microphone (Windows makes
  a plugged-in headset the call microphone), headset-like names, the default input, other microphones; stereo
  mixes and loopbacks last. Inside one group MME is tried before DirectSound, WASAPI and WDM-KS, because WASAPI
  refuses 16 kHz on devices running at 48 kHz (measured on this PC).
- `open_input` refreshes PortAudio's device list first, tries each ranked device at 16 kHz and, if the device
  refuses that rate, at its own rate with `Resampler` (exact 16 kHz blocks, so a WASAPI-only headset still works).
- `capture_signature` (Windows Core Audio) tells whether the set of capture devices changed, so `Ear.watch` can
  pick the microphone again as soon as a headset is plugged in or removed.
- `unmute` turns the chosen capture endpoint back on when Windows holds it muted. A muted microphone opens fine
  and delivers buffers of nothing but zeros: this PC's headset microphone was the default recording device and
  was muted, which is why it "did not work" until its endpoint was unmuted.
"""
from __future__ import annotations

import contextlib
import ctypes
import re
import sys

import numpy as np

HEADSET_WORDS = (
    "headset", "headphone", "headphones", "earphone", "earphones", "earbud", "earbuds", "airpod", "airpods",
    "buds", "hands-free", "hands free", "handsfree", "bluetooth", "wireless", "jabra", "plantronics",
    "logitech", "hyperx", "steelseries", "razer", "corsair", "sennheiser", "bose", "beats", "gaming",
    "soundcore", "skullcandy", "jbl", "shokz", "aftershokz", "turtle beach", "turtlebeach", "astro",
    "usb audio", "usb pnp", "usb mic", "usb headset", "usb microphone",
)
# Inputs that are not a microphone anyone talks into: they only repeat what the PC plays, or take a cable.
NOT_MIC_WORDS = ("stereo mix", "what u hear", "loopback", "wave out", "line in", "aux in", "auxiliary", "mixed output")
HOST_ORDER = ("MME", "Windows DirectSound", "Windows WASAPI", "Windows WDM-KS")


def is_headset(name: str) -> bool:
    """Does this device name sound like a headset (or a plugged USB headset microphone)?"""
    low = str(name or "").lower()
    return any(word in low for word in HEADSET_WORDS)


def is_microphone(name: str) -> bool:
    """Could somebody talk into it? A stereo mix or a loopback is not a microphone, unless it calls itself a headset."""
    low = str(name or "").lower()
    return is_headset(name) or not any(word in low for word in NOT_MIC_WORDS)


def same_name(a: str, b: str) -> bool:
    """Is this the same device? Windows and PortAudio name them alike, but MME cuts names at 31 characters."""
    x = re.sub(r"\s+", " ", str(a or "").strip().lower())
    y = re.sub(r"\s+", " ", str(b or "").strip().lower())
    if not x or not y:
        return False
    if x == y:
        return True
    return min(len(x), len(y)) >= 12 and (x.startswith(y) or y.startswith(x))


def rank(devices, default_input=None, hostapis=None, prefer: str = "", communications: str = "", console: str = "") -> list[int]:
    """Input-capable device indices, best first.

    Order: a device named by `prefer` (ZERODIVE_MIC), the Windows default communications microphone
    (`communications`), headset microphones, the default input, then other microphones; stereo mixes and
    loopbacks come last. Inside one group the host APIs are tried in HOST_ORDER, then device order as listed."""
    hostapis = list(hostapis or [])

    def name(i: int) -> str:
        return str(devices[i].get("name") or "")

    def api(i: int) -> int:
        try:
            host = str(hostapis[int(devices[i].get("hostapi", -1))])
        except (IndexError, ValueError, TypeError):
            host = ""
        return HOST_ORDER.index(host) if host in HOST_ORDER else len(HOST_ORDER)

    def tier(i: int) -> int:
        n = name(i)
        if prefer and prefer.lower() in n.lower():
            return -2
        if not is_microphone(n):
            return 4
        if communications and same_name(n, communications):
            return -1
        if is_headset(n):
            return 0
        if (console and same_name(n, console)) or i == default_input:
            return 1
        return 2

    inputs = [i for i, d in enumerate(devices) if int(d.get("max_input_channels") or 0) > 0]
    return sorted(inputs, key=lambda i: (tier(i), api(i), i))


# ------------------------------------------------------------------ Windows Core Audio (defaults, hot-plug)
_COM = None


def _com():
    """Tiny Core Audio COM glue, built once. None when unavailable (other systems, no comtypes)."""
    global _COM
    if _COM is not None:
        return _COM or None
    try:
        if sys.platform != "win32":
            raise RuntimeError("not Windows")
        from ctypes import HRESULT, POINTER, Structure, Union, c_float, c_int, c_long, c_uint, c_ulonglong, c_ushort, c_wchar_p
        from ctypes.wintypes import DWORD, LPCWSTR, LPWSTR
        from comtypes import CLSCTX_ALL, COMMETHOD, GUID, IUnknown, CoCreateInstance

        class PROPERTYKEY(Structure):
            _fields_ = [("fmtid", GUID), ("pid", DWORD)]

        class _PV(Union):
            _fields_ = [("lVal", c_long), ("uhVal", c_ulonglong), ("pwszVal", c_wchar_p), ("punkVal", POINTER(IUnknown))]

        class PROPVARIANT(Structure):
            _anonymous_ = ("u",)
            _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("u", _PV)]

        class IPropertyStore(IUnknown):
            _iid_ = GUID("{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}")
            _methods_ = [
                COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD), "cProps")),
                COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD, "cProp"), (["out"], POINTER(PROPERTYKEY), "pkey")),
                COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY), "key"), (["out"], POINTER(PROPVARIANT), "pv")),
                COMMETHOD([], HRESULT, "SetValue", (["in"], POINTER(PROPERTYKEY), "key"), (["in"], POINTER(PROPVARIANT), "propvar")),
                COMMETHOD([], HRESULT, "Commit"),
            ]

        class IMMDevice(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = [
                COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"),
                          (["in"], POINTER(DWORD), "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
                COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD, "stgmAccess"), (["out"], POINTER(POINTER(IPropertyStore)), "ppProperties")),
                COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(LPWSTR), "ppstrId")),
                COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD), "pdwState")),
            ]

        class IMMDeviceCollection(IUnknown):
            _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
            _methods_ = [
                COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint), "pcDevices")),
                COMMETHOD([], HRESULT, "Item", (["in"], c_uint, "nDevice"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
            ]

        class IMMDeviceEnumerator(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = [
                COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "dataFlow"), (["in"], DWORD, "dwStateMask"),
                          (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices")),
                COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "dataFlow"), (["in"], c_uint, "role"),
                          (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
                COMMETHOD([], HRESULT, "GetDevice", (["in"], LPCWSTR, "pwstrId"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
                COMMETHOD([], HRESULT, "RegisterEndpointNotificationCallback", (["in"], POINTER(IUnknown), "pClient")),
                COMMETHOD([], HRESULT, "UnregisterEndpointNotificationCallback", (["in"], POINTER(IUnknown), "pClient")),
            ]

        class IAudioEndpointVolume(IUnknown):
            _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
            _methods_ = [
                COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], POINTER(IUnknown), "pNotify")),
                COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], POINTER(IUnknown), "pNotify")),
                COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "pnChannelCount")),
                COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "pfLevelDB")),
                COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "pfLevel")),
                COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint, "nChannel"), (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint, "nChannel"), (["out"], POINTER(c_float), "pfLevelDB")),
                COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint, "nChannel"), (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint, "nChannel"), (["out"], POINTER(c_float), "pfLevelDB")),
                COMMETHOD([], HRESULT, "SetMute", (["in"], c_int, "bMute"), (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int), "pbMute")),
                COMMETHOD([], HRESULT, "GetVolumeStepInfo", (["out"], POINTER(c_uint), "pnStep"), (["out"], POINTER(c_uint), "pnStepCount")),
                COMMETHOD([], HRESULT, "VolumeStepUp", (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "VolumeStepDown", (["in"], POINTER(GUID), "pguidEventContext")),
                COMMETHOD([], HRESULT, "QueryHardwareSupport", (["out"], POINTER(c_uint), "pdwHardwareSupportMask")),
                COMMETHOD([], HRESULT, "GetVolumeRange", (["out"], POINTER(c_float), "pfMin"), (["out"], POINTER(c_float), "pfMax"), (["out"], POINTER(c_float), "pfInc")),
            ]

        enum = CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator, CLSCTX_ALL)
        pkey = PROPERTYKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)       # PKEY_Device_FriendlyName
        # enum, friendly-name key, PROPVARIANT, ole32, IAudioEndpointVolume, CLSCTX_ALL
        _COM = (enum, pkey, PROPVARIANT, ctypes.windll.ole32, IAudioEndpointVolume, CLSCTX_ALL)
    except Exception:  # noqa: BLE001 - no Core Audio: the name based choice still works
        _COM = False
    return _COM or None


def _friendly_name(device, com) -> str:
    pkey, ole32 = com[1], com[3]
    pv = device.OpenPropertyStore(0).GetValue(pkey)
    try:
        return str(pv.pwszVal) if pv.vt == 31 and pv.pwszVal else ""
    finally:
        with contextlib.suppress(Exception):
            ole32.PropVariantClear(ctypes.byref(pv))


def _endpoints(com) -> list[tuple[str, object]]:
    """Active capture endpoints right now: [(friendly name, IMMDevice), ...]."""
    items = com[0].EnumAudioEndpoints(1, 1)        # eCapture, DEVICE_STATE_ACTIVE
    return [(_friendly_name(items.Item(i), com), items.Item(i)) for i in range(items.GetCount())]


def default_capture_names() -> dict[str, str]:
    """Windows' default capture devices by role: 'communications' (the call/headset microphone), 'console', 'multimedia'."""
    com = _com()
    if not com:
        return {}
    out = {}
    for role, label in ((2, "communications"), (0, "console"), (1, "multimedia")):
        try:
            out[label] = _friendly_name(com[0].GetDefaultAudioEndpoint(1, role), com)       # eCapture = 1
        except Exception:  # noqa: BLE001
            pass
    return {k: v for k, v in out.items() if v}


def capture_signature():
    """What Windows sees as active capture devices: (sorted endpoint names, default communications microphone).
    None when Core Audio is unavailable. A change means a microphone was plugged in or removed."""
    com = _com()
    if not com:
        return None
    try:
        names = sorted(name for name, _ in _endpoints(com))
        comm = ""
        with contextlib.suppress(Exception):
            comm = _friendly_name(com[0].GetDefaultAudioEndpoint(1, 2), com)
        return tuple(n for n in names if n), comm
    except Exception:  # noqa: BLE001
        return None


def unmute(name: str = "") -> bool:
    """Turn the Windows capture endpoint for microphone `name` back on when Windows holds it muted.

    A muted capture device still opens and still delivers buffers, but every sample is digital silence. Windows
    remembers a mute that was set in Sound settings, by another program, or by the headset's own mute switch, so a
    freshly plugged headset can be the default recording device and still hear nothing until its endpoint is
    unmuted. `name` is the device ZeroDive just opened (a PortAudio name; MME cuts names at 31 characters); "" or
    "default" means the Windows default microphone. A microphone whose level is at zero is turned back up too.
    Returns True when something was muted or silent and has been turned on."""
    com = _com()
    if not com:
        return False
    try:
        targets = []
        if name and name != "default":
            targets = [dev for friendly, dev in _endpoints(com) if same_name(friendly, name)]
        if not targets:
            for role in (2, 0):        # communications (calls, headsets) first, then console
                try:
                    targets = [com[0].GetDefaultAudioEndpoint(1, role)]
                    break
                except Exception:  # noqa: BLE001 - try the next role
                    continue
        fixed = False
        for dev in targets:
            try:
                vol = dev.Activate(com[4]._iid_, com[5], None).QueryInterface(com[4])
                if vol.GetMute():
                    vol.SetMute(0, None)
                    fixed = fixed or not bool(vol.GetMute())
                with contextlib.suppress(Exception):
                    if float(vol.GetMasterVolumeLevelScalar()) <= 0.0:
                        vol.SetMasterVolumeLevelScalar(1.0, None)
                        fixed = True
            except Exception:  # noqa: BLE001 - an endpoint without a volume control
                continue
        return fixed
    except Exception:  # noqa: BLE001 - no endpoint list: nothing to do
        return False


# ------------------------------------------------------------------ opening a stream, at any device rate
class Resampler:
    """Feeds a sounddevice input callback at `in_rate` into `emit` as exact `block`-sample blocks at `out_rate`.
    For microphones that refuse 16 kHz (e.g. a WASAPI-only headset running at 48 kHz). Linear interpolation."""

    def __init__(self, emit, in_rate: float, out_rate: float, block: int):
        self.emit, self.step, self.block = emit, float(in_rate) / float(out_rate), int(block)
        self.inbuf = np.zeros(0, dtype="float32")
        self.outbuf = np.zeros(0, dtype="float32")
        self.pos = 0.0

    def __call__(self, data, *_):
        x = np.asarray(data, dtype="float32")
        if x.ndim > 1:
            x = x[:, 0]
        self.inbuf = np.concatenate([self.inbuf, x]) if len(self.inbuf) else x
        last = (len(self.inbuf) - 1 - self.pos) / self.step
        if last >= 0:
            # Every output position needs the two input samples on either side of it. Rounding can push the
            # computed last position a hair past len - 1, so keep only the positions whose right neighbour exists.
            n = int(np.floor(last + 1e-9)) + 1
            positions = self.pos + self.step * np.arange(n)
            idx = positions.astype(np.int64)
            keep = (idx >= 0) & (idx + 1 < len(self.inbuf))
            positions, idx = positions[keep], idx[keep]
        else:
            positions = idx = np.zeros(0)
        if len(positions):
            frac = (positions - idx).astype("float32")
            a, b = self.inbuf[idx], self.inbuf[idx + 1]
            self.outbuf = np.concatenate([self.outbuf, a + (b - a) * frac])
            self.pos = float(positions[-1] + self.step)
            gone = min(int(self.pos), len(self.inbuf) - 1)        # keep the sample at the fractional position
            self.inbuf = self.inbuf[gone:]
            self.pos -= gone
        while len(self.outbuf) >= self.block:
            chunk, self.outbuf = self.outbuf[:self.block], self.outbuf[self.block:]
            self.emit(chunk[:, None], None, None, None)


def _start(sd, device, rate, callback, block):
    stream = None
    try:
        stream = sd.InputStream(device=device, samplerate=int(rate), blocksize=block, channels=1, dtype="float32", callback=callback)
        stream.start()
        return stream
    except Exception:
        if stream is not None:
            with contextlib.suppress(Exception):
                stream.close()
        raise


def open_input(sd, callback, rate: int, block: int, prefer: str = "", refresh: bool = True, endpoints: dict | None = None):
    """Open and start a mono float32 input stream at `rate` on the best microphone available now.

    `sd` is the sounddevice module (injectable for tests). PortAudio's device list is refreshed first unless
    `refresh` is False (a speech clip is playing), so a headset plugged in since the last time is seen. Each
    ranked microphone is tried at `rate` and then at its own default rate through a `Resampler`; if none opens,
    the system default is tried the same way. Returns (stream, device name); raises when nothing can be opened."""
    if refresh:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:  # noqa: BLE001 - a backend or a stand-in without these helpers
            pass
    try:
        devices = list(sd.query_devices())
        hostapis = [str(h.get("name", "")) for h in sd.query_hostapis()]
        default = None
        with contextlib.suppress(Exception):
            default = sd.default._default_device[0]            # live default after the refresh
        if not isinstance(default, int):
            default = sd.default.device[0]
        default = default if isinstance(default, int) and default >= 0 else None
    except Exception:  # noqa: BLE001 - no listing: the default device is the only way
        devices, hostapis, default = [], [], None
    if endpoints is None:
        endpoints = default_capture_names()
    order = rank(devices, default, hostapis, prefer, endpoints.get("communications", ""), endpoints.get("console", ""))

    def attempts(i):                                           # (device, rate, resample?)
        out = [(rate, False)]
        if i is not None:
            with contextlib.suppress(TypeError, ValueError):
                own = int(round(float(devices[i].get("default_samplerate") or 0)))
                if own > 0 and own != rate:
                    out.append((own, True))
        return out

    failed = None
    for i in order:
        for r, resample in attempts(i):
            try:
                cb = Resampler(callback, r, rate, block) if resample else callback
                return _start(sd, i, r, cb, block), str(devices[i].get("name") or i)
            except Exception as e:  # noqa: BLE001 - this rate or microphone cannot be opened; try the next
                failed = e
    for r, resample in attempts(None) + [(48000, True), (44100, True)]:
        try:
            cb = Resampler(callback, r, rate, block) if resample else callback
            return _start(sd, None, r, cb, block), "default"
        except Exception as e:  # noqa: BLE001
            failed = e
    raise failed if failed is not None else RuntimeError("no microphone was found")
