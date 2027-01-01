"""Run with PYTHONPATH=src python3 -m unittest discover -s tests."""
import json
import tempfile
import threading
import unittest
from types import SimpleNamespace

from baatsun_tinyasr import ASSETS, LiveCapture, Model


class Decoder:
    def __init__(self):
        self.samples = 0
        self.freed = False

    def tinyasr_session_new(self, *args):
        return 1

    def tinyasr_session_push(self, session, pcm, size):
        self.samples += size
        if self.samples == 1600:
            return b'[{"type":"partial","open":[],"tail":[{"text":"Hi"}]}]'
        return b'[]'

    def tinyasr_session_finish(self, session):
        return json.dumps([
            {"type": "commit", "words": [{"text": "Hello"}]},
            {"type": "commit", "words": [{"text": "world"}, {"text": "!", "join": True}]},
        ])

    def tinyasr_session_free(self, session):
        self.freed = True


class StreamingTest(unittest.TestCase):
    def test_preview_and_drain(self):
        lib = Decoder()
        model = SimpleNamespace(lib=lib, weights={"en-ru-uk.tzf": 1}, language="en", lid=None)
        preview = threading.Event()
        seen = []

        def show(text):
            seen.append(text)
            preview.set()

        with tempfile.NamedTemporaryFile() as audio:
            capture = LiveCapture(model, audio.name, 5, "", show)
            capture.start()
            try:
                audio.write(bytes(44) + b"\x10\x00" * 1600)
                audio.flush()
                self.assertTrue(preview.wait(2))
                self.assertEqual(seen, ["Hi"])
                audio.write(bytes(320))
                audio.flush()
                self.assertEqual(capture.collect(), "Hello world!")
                self.assertEqual(lib.samples, 1760)
                self.assertTrue(lib.freed)
            finally:
                capture.abort()

    @unittest.skipUnless((ASSETS / "libtinyasr.so").exists(), "build TinyASR first")
    def test_native_silence(self):
        for language in ("en", "hi", "hi-Deva", "ur", None):
            with self.subTest(language=language), tempfile.NamedTemporaryFile() as audio:
                model = Model(language)
                try:
                    audio.write(bytes(44 + 32000))
                    audio.flush()
                    capture = LiveCapture(model, audio.name, 5, "Baatsun", self.fail)
                    capture.start()
                    self.assertEqual(capture.collect(), "")
                finally:
                    model.close()
