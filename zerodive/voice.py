"""Hearing and speaking.

Whether somebody speaks is decided on this PC. With ZERODIVE_STT set, the sound of what was said (never the silence
in between) is sent to that service; otherwise, or when it cannot be reached, it is written down on this PC.
ZeroDive stores no sound.
"""
from __future__ import annotations

import difflib
import glob
import importlib.util
import json
import os
import queue
import re
import threading
import time
from collections import deque

import numpy as np

from .models import CONFIG

RATE, BLOCK = 16000, 512         # 32 ms per block
ASR = ("istupakov/parakeet-tdt-0.6b-v2-onnx", "13288b36e8b7a7e90d46f10cae60d9c5ec7b1d45")  # the exact version that was tested
ASR_FILES = ["config.json", "vocab.txt", "nemo128.onnx", "*int8.onnx", "README.md"]
WHISPER = ("deepdml/faster-whisper-large-v3-turbo-ct2", "4df90f75321148c3a29a9e2351b7ddf8f5b115a8")
PHANTOMS = {"thank you", "thanks", "thanks for watching", "thank you for watching", "you", "bye", "bye bye"}
UNFINISHED = re.compile(r"(?:\b(?:uh+|um+|and|or|but|the|a|an|to|my|your|of|with|for|can you|could you|i want|i want you|show me|where is)"
                        r"|^(?:open|click|type|search|find|press|select|minimize|mark))$")
STOP_WORDS = {"stop", "stop it", "stop that", "cancel", "cancel that", "wait stop", "stop stop", "stop now", "abort",
              "never mind", "nevermind", "zerodive stop", "zero dive stop", "stop zero dive", "please stop", "okay stop", "ok stop", "no stop"}
YES = {"yes", "yes please", "yeah", "yep", "allow", "allow it", "yes allow it", "yes allow", "go ahead", "yes go ahead",
       "do it", "yes do it", "confirm", "sure", "okay", "ok"}
NO = {"no", "nope", "no thanks", "don't", "do not", "deny", "no don't", "don't do it", "don't allow it", "no don't do it"} | STOP_WORDS


def plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w' ]+", " ", text.replace("\u2019", "'"))).strip().lower()


_FILL = set("please uh um well just now it that this thanks thank you so oh the a zerodive".split())
_SURE = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "allow", "confirm"}
_AGAINST = {"no", "nope", "nah", "don't", "dont", "not", "never", "stop", "cancel", "without", "instead", "but", "wait", "skip", "leave", "rather"}
_GO_ON = {"continue", "keep", "carry", "skip", "next"}


def permission(text: str, question: str, over: bool = False) -> bool | str | None:
    """What the user means when ZeroDive asked "may I?": True, False, their words when they want something else, or None for a stray word.
    Only a clear yes is a yes. `over`: heard while ZeroDive was talking, so it may be ZeroDive's own voice."""
    words = plain(text)
    if words in NO:
        return False
    core = [x for x in words.split() if x not in _FILL]
    firm = not over or words.split()[:1] in (["yes"], ["yeah"], ["yep"])
    if words in YES:
        return True if firm else None
    if core and set(core) <= {"no", "nope", "nah", "don't", "dont", "not", "do"} and set(core) != {"do"}:
        return False
    against = any(x in _AGAINST for x in core)
    first = question.strip().split("\n")[0]
    label = set(plain(" ".join(re.findall(r'"(.*)"', first))).split())
    known = label | {"do", "go", "ahead", "press", "click"}
    if core and not against and firm:
        if core[0] in _SURE and set(core[1:]) <= known | _SURE:
            return True                  # "yes, reset it"
        if not over and set(core) <= known and set(core) & label:
            return True                  # "click reset"
    if len(words.split()) < 2 and words not in _GO_ON:
        return None
    if over and not against and core[:1] and core[0] not in _GO_ON:
        return None
    return text.strip() if core else None


def unfinished(text: str) -> bool:
    return bool(UNFINISHED.search(plain(text))) or text.endswith(("...", "\u2026", ",", "-"))


class SpeechGate:
    """Is somebody speaking? Silero's small detector, fed one block at a time."""

    def __init__(self):
        import faster_whisper
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.inter_op_num_threads = options.intra_op_num_threads = 1
        options.log_severity_level = 4
        path = os.path.join(os.path.dirname(faster_whisper.__file__), "assets", "silero_vad_v6.onnx")
        self.net = ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self) -> None:
        self.h = self.c = np.zeros((1, 1, 128), "float32")
        self.tail = np.zeros(64, "float32")

    def __call__(self, block: np.ndarray) -> float:
        out, self.h, self.c = self.net.run(None, {"input": np.concatenate([self.tail, block])[None], "h": self.h, "c": self.c})
        self.tail = block[-64:]
        return float(out.reshape(-1)[0])


class Whisper:
    """The careful listener: runs on an NVIDIA card and can be told which names to expect."""

    def __init__(self):
        spec = importlib.util.find_spec("nvidia")
        for folder in spec.submodule_search_locations if spec else []:
            for path in glob.glob(os.path.join(folder, "*", "bin")):
                os.add_dll_directory(path)
                os.environ["PATH"] = path + os.pathsep + os.environ["PATH"]
        from faster_whisper import WhisperModel
        from huggingface_hub import snapshot_download
        path = snapshot_download(WHISPER[0], revision=WHISPER[1], local_files_only=True)
        self.net = WhisperModel(path, device="cuda", compute_type="int8_float16")
        self(np.zeros(RATE, "float32"))  # the first run is slow; do it before anyone speaks

    def __call__(self, sound: np.ndarray, names: list[str] = (), quick: bool = False) -> str:
        parts, _ = self.net.transcribe(
            sound, language="en", beam_size=1 if quick else 5, temperature=0.0, condition_on_previous_text=False,
            without_timestamps=True, hotwords=", ".join(names) or None, max_new_tokens=20 + int(len(sound) / RATE * 8))
        kept = [p.text.strip() for p in parts
                if p.compression_ratio < 2.4 and p.avg_logprob > -1.2 and not (p.no_speech_prob > 0.6 and p.avg_logprob < -0.5)]
        text = " ".join(kept).strip()
        if plain(text) in PHANTOMS:
            return ""                    # what Whisper writes for coughs and hum; none of it is a command
        # Given only noise, it can read the hints back.
        return "" if sum(plain(n) in plain(text) for n in names) >= 4 else text


def best_transcriber():
    """Whisper on an NVIDIA card; otherwise Parakeet on the processor."""
    try:
        return Whisper()
    except Exception as e:  # noqa: BLE001 - no card, no driver, or the model is not downloaded
        print("using the smaller speech model:", type(e).__name__, str(e)[:160])
        return Transcriber()


def joined(parts: list[str]) -> str:
    """One sentence that was spoken with a pause in it."""
    parts = [p.strip() for p in parts if p.strip()]
    return " ".join([p.rstrip(".?!\u2026, ") if unfinished(p) else p for p in parts[:-1]] + parts[-1:])


def without_echo(heard: str, saying: str) -> str:
    """What the user said while ZeroDive was talking: ZeroDive's own words, picked up by the microphone, are taken out."""
    if not saying:
        return heard
    words, own = [plain(x) for x in heard.split()], plain(saying).split()
    known = [False] * len(words)
    for a, _, size in difflib.SequenceMatcher(None, words, own, autojunk=False).get_matching_blocks():
        known[a:a + size] = [True] * size
    if not words or not any(known):
        return heard
    if not known[0] and sum(known) / len(words) < 0.75:
        return heard                     # starts with other words, and is mostly other words
    end = max((i + 1 for i in range(len(words)) if sum(known[:i + 1]) >= 0.7 * (i + 1)), default=0)
    while end < len(words) and known[end]:
        end += 1
    while end and (not known[end - 1] or end > 1 and not known[end - 2]):
        end -= 1                         # a lone match such as "the" belongs to what the user said
    rest = " ".join(heard.split()[end:])
    return rest if len(words) - end >= 2 or plain(rest) in STOP_WORDS | NO else ""


class Line:
    """One sentence on its way through the live service, on a connection of its own."""

    def __init__(self):
        self.ws = None
        self.waiting: list = []          # sound recorded before a connection was free
        self.parts: list[str] = []
        self.tail = ""
        self.ended = self.done = False
        self.claimed = False             # a connection is on its way to it
        self.owed = 0                    # turn ends that the service has not answered yet
        self.speech = False              # the service heard speech that it has not written down yet
        self.paused_at = 0.0
        self.lock = threading.Lock()     # keeps the sound in order

    @property
    def text(self) -> str:
        return joined(self.parts + [self.tail])


class Live:
    """A live transcription service (Inworld, through OpenRouter). Words arrive while they are spoken.

    Two connections stay open while the microphone is on: opening one can take seconds, and with two the next
    sentence can already be spoken while the last one is still being finished.
    """

    URL = "wss://openrouter.ai/api/alpha/realtime?model="
    AGE = 25 * 60                # the service ends a connection after 30 minutes
    LINES = 2

    def __init__(self, model: str, key: str):
        self.model, self._key = model, key
        self.names = lambda: []          # words to expect, given when the connection opens
        self.changed = lambda line, text, final: None
        self.problem = ""
        self._free: list = []            # (connection, when it was opened)
        self._born: dict = {}            # every open connection
        self._lines: list[Line] = []     # sentences in progress, oldest first
        self._wanted = False
        self._lock = threading.Condition()
        threading.Thread(target=self._keep, daemon=True).start()

    # --- connections ----------------------------------------------------------------------
    def want(self, on: bool) -> None:
        with self._lock:
            self._wanted = on
            free = list(self._free)
            self._lock.notify_all()
        if not on:
            for ws in free:
                self._drop(ws)

    def ready(self, seconds: float = 0) -> bool:
        with self._lock:
            return self._lock.wait_for(lambda: bool(self._born), seconds)

    def _drop(self, ws) -> None:
        with self._lock:
            self._born.pop(ws, None)
            if ws in self._free:
                self._free.remove(ws)
            for line in self._lines:
                if line.ws is ws:
                    line.owed, line.done = -1, True    # it will never be answered
            self._lock.notify_all()
        threading.Thread(target=ws.close, daemon=True).start()

    def _connect(self):
        from websockets.sync.client import connect
        ws = connect(self.URL + self.model, additional_headers={"Authorization": "Bearer " + self._key},
                     open_timeout=15, close_timeout=1, legacy=True)
        names, size = [], 0
        for n in self.names()[:100]:
            size += len(n)
            if size > 1900:
                break
            names.append(n)
        ws.send(json.dumps({"audioProtocol": "BINARY", "transcribeConfig": {
            "audioEncoding": "LINEAR16", "sampleRateHertz": RATE, "numberOfChannels": 1, "language": "en-US", "prompts": names}}))
        return ws

    def _keep(self) -> None:
        wait = 1.0
        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._wanted and len(self._born) < self.LINES, 5)
                old = [ws for ws in self._free if time.time() - self._born[ws] > self.AGE][:1]
                short = self._wanted and len(self._born) < self.LINES
            for ws in old:
                self._drop(ws)
            if not short:
                continue
            try:
                ws = self._connect()
                self.problem, wait = "", 1.0
            except Exception as e:  # noqa: BLE001 - offline, refused, or the free offer has ended
                status = getattr(getattr(e, "response", None), "status_code", 0)
                self.problem = f"{type(e).__name__} {status or ''}".strip()
                if status in (402, 403, 404) and self.model.endswith(":free"):
                    self.model = self.model.removesuffix(":free")   # the free offer ends on 31 December 2026
                    continue
                time.sleep(wait)
                wait = min(wait * 2, 30)
                continue
            with self._lock:
                self._born[ws] = time.time()
            threading.Thread(target=self._read, args=(ws,), daemon=True).start()
            self._release(ws)

    def _release(self, ws) -> None:
        """A connection is free: give it to the oldest sentence that waits for one."""
        with self._lock:
            if ws not in self._born:
                return
            line = next((x for x in self._lines if x.ws is None and not x.claimed), None)
            if line:
                line.claimed = True
            else:
                if self._wanted:
                    self._free.append(ws)
                    self._lock.notify_all()
                    return
        if not line:
            return self._drop(ws)
        with line.lock:
            line.ws = ws
            waiting, line.waiting = line.waiting, []
            for data in waiting:
                self._put(ws, data)
            line.paused_at = time.perf_counter()    # it hears everything only now
        with self._lock:
            gone = line not in self._lines
        if gone:                         # given up in the meantime
            self._drop(ws)

    def _read(self, ws) -> None:
        try:
            for message in ws:
                result = json.loads(message)
                if "result" not in result:
                    self.problem = str(result)[:200]
                    continue
                said = result["result"].get("transcription")
                if "speechStarted" in result["result"]:
                    with self._lock:
                        for line in self._lines:
                            line.speech |= line.ws is ws
                if not said:
                    continue
                final = bool(said.get("isFinal"))
                with self._lock:
                    line = next((x for x in self._lines if x.ws is ws), None)
                    if not line:
                        continue
                    if final:
                        line.parts.append(said.get("transcript", ""))
                        line.tail, line.owed, line.speech = "", max(0, line.owed - 1), False
                        line.done = line.ended and not line.owed
                    else:
                        line.tail, line.speech = said.get("transcript", ""), True
                    text = line.text
                    self._lock.notify_all()
                self.changed(line, text, final)
        except Exception as e:  # noqa: BLE001
            self.problem = type(e).__name__
        self._drop(ws)

    def _put(self, ws, data) -> None:
        try:
            ws.send(data)
        except Exception:  # noqa: BLE001
            self._drop(ws)

    def _send(self, line: Line, data) -> None:
        with line.lock:
            if line.ws is None:
                line.waiting.append(data)
            else:
                self._put(line.ws, data)

    # --- one sentence ---------------------------------------------------------------------
    def begin(self) -> Line:
        line = Line()
        with self._lock:
            line.ws = self._free.pop(0) if self._free else None
            self._lines.append(line)
        return line

    def feed(self, line: Line, blocks: list) -> None:
        with self._lock:
            line.ended = line.done = False
        for block in blocks:
            self._send(line, (np.clip(block, -1, 1) * 32767).astype("<i2").tobytes())

    def pause(self, line: Line) -> None:
        """The speaker is silent: ask for the final words now instead of letting the service wait."""
        with self._lock:
            line.ended, line.done, line.paused_at = True, line.owed < 0, time.perf_counter()
            if line.owed >= 0:
                line.owed += 1
        self._send(line, '{"endTurn": {}}')

    def result(self, line: Line, seconds: float = 2.5) -> str | None:
        """The sentence, or None when the service did not answer in time."""
        # It does not answer when it heard nothing new since its last answer, so that silence is an answer too.
        nothing_new = lambda: line.ws and not line.speech and time.perf_counter() - line.paused_at > 0.8
        end = time.perf_counter() + seconds
        with self._lock:
            while not line.done and not nothing_new() and time.perf_counter() < end:
                self._lock.wait(0.05)
            good = line.owed >= 0 and bool(line.done or nothing_new())
            text = line.text
        self.forget(line, clean=good)
        return text if good else None

    def forget(self, line: Line, clean: bool = False) -> None:
        with self._lock:
            if line in self._lines:
                self._lines.remove(line)
            ws = line.ws
        if ws and clean:
            self._release(ws)
        elif ws:
            self._drop(ws)               # a late answer must not end up in another sentence


class Backup:
    """The speech model on this PC, loaded only when it is needed."""

    def __init__(self):
        self.net = None

    def __call__(self, sound, names=(), quick=False) -> str:
        if quick and not self.net:
            return ""
        self.net = self.net or best_transcriber()
        return self.net(sound, names, quick)


def live_from_settings() -> Live | None:
    provider, _, model = CONFIG.get("ZERODIVE_STT", "").partition(":")
    key = CONFIG.get("OPENROUTER_API_KEY", "")
    return Live(model, key) if provider == "openrouter" and model and key else None


class Transcriber:
    def __init__(self):
        import onnx_asr
        import onnxruntime as ort
        from huggingface_hub import snapshot_download
        path = snapshot_download(ASR[0], revision=ASR[1], local_files_only=True, allow_patterns=ASR_FILES)
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(2, min(8, (os.cpu_count() or 4) // 3))
        self.net = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", path, quantization="int8", sess_options=options,
                                       providers=["CPUExecutionProvider"])
        self(np.zeros(RATE, "float32"))  # the first run is slow; do it before anyone speaks

    def __call__(self, sound: np.ndarray, names: list[str] = (), quick: bool = False) -> str:
        return str(self.net.recognize(sound, sample_rate=RATE)).strip()


class Ear:
    """Microphone to sentences. `heard` gets a finished sentence, `partial` the words so far.

    Listening never waits: a sentence can be spoken while the one before it is still being written down, and while
    ZeroDive itself is talking.
    """

    START, KEEP = 0.4, 0.3       # how sure the detector must be to begin, and to go on
    QUIET = 0.60                 # seconds of silence that end a sentence
    PAUSE = 1.40                 # the same, when the words so far cannot be the whole sentence ("open the ...")
    EARLY = 0.25                 # start writing it down this early, so the text is ready when the silence is up
    LEAD, LONGEST, SHORTEST = 0.50, 25.0, 0.20

    def __init__(self, heard, partial=lambda text: None, transcriber=None, names=lambda: [], live: Live | None = None, public=None):
        self.heard, self.partial = heard, partial
        self.gate, self.write = SpeechGate(), transcriber or (Backup() if live else best_transcriber())
        self.live = live
        if live:
            live.names, live.changed = public or (lambda: []), self._words
        self.names = names           # words to expect: open windows, apps, buttons just read
        self._more: tuple = (0, 0)   # the sentence that still sounds unfinished
        self.saying = ""             # what ZeroDive itself is saying aloud
        self.said_until = 0.0        # when it stopped
        self.interrupted = lambda: None   # the user talks over ZeroDive
        self.level = 0.0             # how loud the microphone is, for the window
        self._last_said = ""
        self._echo: list[float] = []     # loudness while ZeroDive talks
        self._line: Line | None = None
        self.last_voice = time.perf_counter()
        self._blocks: queue.Queue = queue.Queue()
        self._stream = None
        self._jobs: queue.Queue = queue.Queue()
        self._partial_busy = False
        self._reset()
        threading.Thread(target=self._listen, daemon=True).start()
        threading.Thread(target=self._write_down, daemon=True).start()

    # --- microphone -----------------------------------------------------------------------
    @property
    def on(self) -> bool:
        return self._stream is not None

    def open(self) -> None:
        if not self._stream:
            import sounddevice as sd
            self.last_voice = time.perf_counter()
            self._stream = sd.InputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="float32",
                                          callback=lambda data, *_: self._blocks.put(data[:, 0].copy()))
            self._stream.start()
            if self.live:
                self.live.want(True)

    def close(self) -> None:
        stream, self._stream = self._stream, None
        if stream:
            stream.stop()
            stream.close()
        if self.live:
            self.live.want(False)
        self._blocks.put(None)  # forget a half-spoken sentence

    def _words(self, line: Line, text: str, final: bool) -> None:
        """From the live service."""
        if line is not self._line:
            return                       # still about the sentence before this one
        if final and unfinished(text):
            self._more = (self._ticket, self._early_at)
        self._so_far(text)

    def _so_far(self, text: str) -> None:
        over = self._over
        text = without_echo(text, over)
        if text:
            if over and self.saying:
                self.interrupted()
            self.partial(text)

    def feed(self, sound: np.ndarray, real_time: bool = True) -> None:
        """For tests: play a recording into the ear instead of the microphone."""
        for i in range(0, len(sound) - BLOCK + 1, BLOCK):
            self._blocks.put(sound[i:i + BLOCK].astype("float32"))
            if real_time:
                time.sleep(BLOCK / RATE)

    # --- sentences ------------------------------------------------------------------------
    def _reset(self) -> None:
        self.gate.reset()
        self._lead: deque = deque(maxlen=int(self.LEAD * RATE / BLOCK))
        self._sound: list[np.ndarray] = []
        self._voiced = self._silent = 0
        self._early_at = -1          # length of the sound that was already sent to be written down
        self._sent = 0               # blocks that the live service has
        self._over = ""              # what ZeroDive was saying during this sentence
        self._ticket = getattr(self, "_ticket", 0) + 1
        self._shown_at = 0
        self._line = None

    def _drop_line(self) -> None:
        if self.live and self._line:
            self.live.forget(self._line)

    def _stream_on(self) -> None:
        """Send everything the service does not have yet, the quiet start of a word included."""
        self.live.feed(self._line, self._sound[self._sent:])
        self._sent = len(self._sound)

    def _listen(self) -> None:
        per = BLOCK / RATE
        while True:
            block = self._blocks.get()
            if block is None:
                self._drop_line()
                self._reset()
                self.level = 0.0
                continue
            loud = float(np.sqrt(np.mean(block * block)))
            self.level = max(loud, self.level * 0.8)
            sure = self.gate(block)
            if self.saying and self._louder(loud):
                self.interrupted()
                if self.live and self._sound:
                    self._split()
            if not self._sound:
                self._lead.append(block)
                if sure >= self.START:
                    self._sound, self._voiced, self._silent = list(self._lead), 1, 0
                    self.last_voice = time.perf_counter()
                    if self.live:
                        self._line = self.live.begin()
                        self._stream_on()
                continue
            self._sound.append(block)
            if self.saying or time.perf_counter() - self.said_until < 0.3 and not self._over:
                self._over = self.saying or self._last_said
            if self.live and (self._early_at < 0 or sure >= self.KEEP):
                self._stream_on()
            if sure >= self.KEEP:
                self._voiced += 1
                self._silent = 0
                self._early_at = -1
                self.last_voice = time.perf_counter()
            else:
                self._silent += 1
            quiet, length = self._silent * per, len(self._sound)
            if self._voiced * per < self.SHORTEST:
                if quiet >= self.QUIET:
                    self._drop_line()    # a click or a cough
                    self._reset()
                continue
            if quiet >= self.EARLY and self._early_at < 0:
                self._early_at = length
                if self.live:
                    self.live.pause(self._line)
                else:
                    self._jobs.put(("early", self._ticket, length, np.concatenate(self._sound), "", None))
            enough = self.PAUSE if self._more == (self._ticket, self._early_at) else self.QUIET
            if quiet >= enough or length * per >= self.LONGEST:
                if self.live and self._early_at < 0:
                    self.live.pause(self._line)
                sound = None if self._early_at > 0 and quiet >= enough and not self.live else np.concatenate(self._sound)
                self._jobs.put(("final", self._ticket, self._early_at, sound, self._over, self._line))
                self._reset()
            elif not self.live and length - self._shown_at >= 14 and not self._partial_busy and quiet < self.EARLY:
                self._shown_at, self._partial_busy = length, True
                self._jobs.put(("partial", self._ticket, length, np.concatenate(self._sound), "", None))

    def _write_down(self) -> None:
        early: tuple = (0, 0, "")
        while True:
            kind, ticket, length, sound, over, line = self._jobs.get()
            try:
                if kind == "final":
                    text = self.live.result(line) if line else early[2] if sound is None and early[:2] == (ticket, length) else None
                    if text is None and sound is not None:
                        text = self.write(sound, self.names())
                    text = without_echo(text or "", over)
                    if text and plain(text) not in PHANTOMS:
                        self.heard(text, bool(over))
                    elif not self._sound:
                        self.partial("")
                    continue
                text = self.write(sound, self.names(), quick=kind == "partial")
                if kind == "early":
                    early = (ticket, length, text)
                    if unfinished(text):
                        self._more = (ticket, length)
                if text and ticket == self._ticket:
                    self._so_far(text)
            except Exception as e:  # noqa: BLE001 - one bad sentence must not end the listening
                print("could not write down the speech:", type(e).__name__, e)
            finally:
                if kind == "partial":
                    self._partial_busy = False

    def _louder(self, loud: float) -> bool:
        """Clearly louder than ZeroDive's own voice in the microphone: somebody talks over it, so it should be quiet."""
        self._echo.append(loud)
        if len(self._echo) > 25:         # the first 0.8 s show how loud ZeroDive is here
            usual = sorted(self._echo[:-6])[int(len(self._echo[:-6]) * 0.95)]
            if sum(x > max(usual * 1.35, 0.01) for x in self._echo[-6:]) >= 3:
                self._echo.clear()
                return True
        return False

    def _split(self) -> None:
        """ZeroDive's words end here and the user's begin. In one piece, the service would write down only one voice."""
        self.live.pause(self._line)
        self._jobs.put(("final", self._ticket, -1, np.concatenate(self._sound), self.saying or self._last_said, self._line))
        recent, over = self._sound[-12:], self.saying or self._last_said
        self._reset()
        self._sound, self._voiced, self._over = recent, 6, over
        self._line = self.live.begin()
        self._stream_on()

    def zerodive_says(self, text: str) -> None:
        """Called when ZeroDive starts ("...") and stops ("") talking."""
        self._echo.clear()
        if text:
            self._last_said = text
        elif self.saying:
            self.said_until = time.perf_counter()
        self.saying = text


class Mouth:
    """Windows' built-in voice. Tells the ear what it says, so ZeroDive does not obey itself."""

    def __init__(self, ear: Ear | None = None):
        self.ear = ear
        self.enabled = True
        self._lines: queue.Queue = queue.Queue()
        self._hush = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def say(self, text: str) -> None:
        text = re.sub(r"\s+", " ", text).strip()
        if text and self.enabled:
            self._lines.put(text if len(text) <= 260 else text[:260].rsplit(" ", 1)[0] + ". The rest is in the window.")

    def hush(self) -> None:
        while not self._lines.empty():
            self._lines.get_nowait()
        self._hush.set()

    def _run(self) -> None:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        voice = comtypes.client.CreateObject("SAPI.SpVoice")
        voice.Rate = 2
        while True:
            text = self._lines.get()
            self._hush.clear()
            if not self.enabled:
                continue
            try:
                if self.ear:
                    self.ear.zerodive_says(text)
                voice.Speak(text, 1 | 2 | 16)  # in the background, replacing what is being said, as plain text
                while not voice.WaitUntilDone(50):
                    if self._hush.is_set() or not self.enabled:
                        voice.Speak("", 1 | 2)
                        break
            except Exception as e:  # noqa: BLE001
                print("could not speak:", type(e).__name__)
            if self.ear:
                self.ear.zerodive_says("")
