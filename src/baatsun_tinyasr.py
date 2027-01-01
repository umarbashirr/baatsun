"""Local streaming recognition using TinyASR's C API."""
from array import array
import ctypes as C
import json
import os
from pathlib import Path
import threading

ASSETS = Path(__file__).resolve().parents[1] / "tinyasr"
MODELS = {"en": "en-ru-uk.tzf", "hi": "hi-mr-ur.tzf",
          "hi-Deva": "hi-mr-ur.tzf", "ur": "hi-mr-ur.tzf"}


def _library():
    lib = C.CDLL(str(ASSETS / "libtinyasr.so"))
    ptr, string, size, uint = C.c_void_p, C.c_char_p, C.c_size_t, C.c_uint32
    signatures = {
        "tinyasr_load_file": (ptr, string, string, string, size),
        "tinyasr_set_threads": (None, ptr, uint),
        "tinyasr_free": (None, ptr),
        "tinyasr_session_new": (ptr, ptr, string, ptr, uint, C.c_int, string, size),
        "tinyasr_session_set_context": (None, ptr, string, string, string, C.c_float),
        "tinyasr_session_push": (string, ptr, ptr, size),
        "tinyasr_session_finish": (string, ptr),
        "tinyasr_session_free": (None, ptr),
        "tinylid_load": (ptr, string, size),
        "tinylid_set_vad": (C.c_int, ptr, string, size),
        "tinylid_detect": (C.c_int, ptr, ptr, size, string, string, size, ptr),
        "tinylid_free": (None, ptr),
    }
    for name, (result, *args) in signatures.items():
        function = getattr(lib, name)
        function.restype = result
        function.argtypes = args
    return lib


class Model:
    """The daemon owns the weights. Each recording gets fresh decoder state."""

    def __init__(self, language):
        self.lib = _library()
        self.language = language
        self.weights = {}
        self.lid = None
        vad = ASSETS / "silero_vad.onnx"
        for name in set(MODELS.values()) if language is None else [MODELS[language]]:
            error = C.create_string_buffer(512)
            handle = self.lib.tinyasr_load_file(
                bytes(ASSETS / name), bytes(vad), error, len(error))
            if not handle:
                raise RuntimeError(error.value.decode())
            self.weights[name] = handle
            self.lib.tinyasr_set_threads(handle, min(4, os.cpu_count() or 1))
        if language is None:
            data = (ASSETS / "tinylid.bin").read_bytes()
            self.lid = self.lib.tinylid_load(data, len(data))
            data = vad.read_bytes()
            if not self.lid or self.lib.tinylid_set_vad(self.lid, data, len(data)) != 0:
                raise RuntimeError("Could not initialize language detection")

    def close(self):
        for handle in self.weights.values():
            self.lib.tinyasr_free(handle)
        self.weights.clear()
        if self.lid:
            self.lib.tinylid_free(self.lid)
            self.lid = None


def render(words):
    return "".join(("" if w.get("join") else " ") + w["text"] for w in words).strip()


class LiveCapture(threading.Thread):
    def __init__(self, model, path, beam, vocabulary, preview):
        super().__init__(name="tinyasr", daemon=True)
        self.model = model
        self.lib = model.lib
        self.path = path
        self.beam = beam
        self.vocabulary = vocabulary
        self.preview = preview
        self.done = threading.Event()
        self.cancelled = False
        self.error = None
        self.session = None
        self.words = []
        self.last = ""

    def collect(self):
        self.done.set()
        self.join()
        if self.error:
            raise self.error
        return render(self.words)

    def abort(self):
        self.cancelled = True
        self.done.set()
        self.join()

    def _reset(self, language):
        if self.session:
            self.lib.tinyasr_session_free(self.session)
        error = C.create_string_buffer(512)
        self.session = self.lib.tinyasr_session_new(
            self.model.weights[MODELS[language]], language.encode(), None,
            self.beam, 0, error, len(error))
        if not self.session:
            raise RuntimeError(error.value.decode())
        self.language = language
        self.words.clear()
        if self.vocabulary:
            self.lib.tinyasr_session_set_context(
                self.session, self.vocabulary.encode(), None, None, 0)

    def _events(self, raw):
        for event in json.loads(raw):
            kind = event["type"]
            if kind == "commit":
                self.words.extend(event["words"])
            elif kind == "replace":
                self.words = event["words"]
            elif kind == "partial":
                text = render(self.words[-60:] + event["open"] + event["tail"])
                if text != self.last and not self.done.is_set():
                    self.preview(text)
                    self.last = text

    def _push(self, samples):
        self._events(self.lib.tinyasr_session_push(self.session, *samples.buffer_info()))

    def _detect(self, samples, threshold):
        lang = C.create_string_buffer(32)
        confidence = C.c_float()
        found = self.lib.tinylid_detect(
            self.model.lid, *samples.buffer_info(), b"en,hi,ur", lang,
            len(lang), C.byref(confidence))
        if found == 1 and confidence.value >= threshold:
            code = lang.value.decode()
            if code == "hi":
                code = "hi-Deva"
            if code in MODELS and code != self.language:
                self._reset(code)
                self._push(samples)

    def run(self):
        try:
            self._reset(self.model.language or "en")
            checks = [(2, .75), (5, .6), (10, .6)] if self.model.lid else []
            prefix = array("f")
            has_signal = False
            # pw-record writes a 44-byte PCM WAV header. Ignore the data
            # length field, which isn't finalized until the recorder exits.
            with open(self.path, "rb") as audio:
                audio.seek(44)
                while not self.cancelled:
                    # Observe shutdown before reading so a concurrent stop
                    # always drains the final bytes written by PipeWire.
                    stopped = self.done.is_set()
                    chunk = audio.read(3200)
                    if not chunk:
                        if stopped:
                            break
                        self.done.wait(.04)
                        continue
                    # Digital silence can otherwise produce a spurious
                    # sentence on finish, especially with context bias.
                    if not has_signal:
                        if not any(chunk):
                            continue
                        has_signal = True
                    samples = array("f", (v / 32768 for v in array("h", chunk)))
                    self._push(samples)
                    if checks:
                        prefix.extend(samples)
                        if len(prefix) >= checks[0][0] * 16000:
                            self._detect(prefix, checks.pop(0)[1])
            if not self.cancelled and has_signal:
                if checks and prefix:
                    self._detect(prefix, .4)
                self._events(self.lib.tinyasr_session_finish(self.session))
        except Exception as exc:
            self.error = exc
        finally:
            if self.session:
                self.lib.tinyasr_session_free(self.session)
