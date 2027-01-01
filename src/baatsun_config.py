"""Shared config for the daemon and everything that reads its settings —
stdlib only, so it can be imported from the venv or from system Python
unmodified.

The application window is an Electron app and does not import this module; it
mirrors it in electron/src/main/store.js, which reads and writes the same files
with the same shapes and the same permissions. DEFAULT_CONFIG below and DEFAULTS
there are the same dictionary, and when one changes so must the other.

Settings changed in that window are written here; baatsun.py reads them at
startup. An environment variable (BAATSUN_STT_BACKEND) still overrides the config file, for anyone who prefers to
pin it in systemd/baatsun.service instead of using the Settings page.
"""
import json
import os

CONFIG_DIR = os.path.expanduser("~/.config/baatsun")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
API_KEY_PATH = os.path.join(CONFIG_DIR, "openai.key")
STT_KEY_PATH = os.path.join(CONFIG_DIR, "elevenlabs.key")

# Transcripts are cleaned up by OpenAI when the focused window looks like prose
# (a browser on LinkedIn/X, a chat app) rather than a developer context. Only
# the transcript text is sent — never the audio, which stays on this machine.
DEFAULT_CLEANUP_MODEL = "gpt-6-luna"
# GPT-6 Luna is a reasoning model: it can think before answering. Baatsun
# ships "low": proofreading needs a little thought, not much, and every second
# of thinking is a second before the text appears. ("medium" is OpenAI's own
# default for Luna.) "none" is fastest and "high" slowest. Older,
# non-reasoning models (gpt-4o-mini, gpt-4.1-*) ignore this. xhigh and max
# exist too but are pointless for proofreading.
CLEANUP_REASONING_CHOICES = ["none", "low", "medium", "high"]
DEFAULT_CLEANUP_REASONING = "low"
CLEANUP_SCOPE_CHOICES = ["prose", "all"]

# TinyASR runs offline. ElevenLabs sends audio to Scribe.
STT_BACKEND_CHOICES = ["local", "elevenlabs"]
# "grammar" and "natural" are both offered in Settings. Cleanup now uses one
# editor prompt for either; the distinction is kept so existing configs load.
CLEANUP_STRENGTH_CHOICES = ["grammar", "natural"]

DEFAULT_CONFIG = {
    # What the app window greets you by. Empty means "work it out from the
    # system", which on most machines means the login name -- a handle, not a
    # name, and not something to greet anyone by if they'd rather it didn't.
    # Read only by the GUI; the daemon never looks at it.
    "display_name": "",
    # "local" or "elevenlabs" — see STT_BACKEND_CHOICES. Local by default so an
    # upgrade never starts sending audio off the machine on its own.
    "stt_backend": "local",
    "hotkey": "ctrl+super",
    # "hold" records only while the hotkey is down. "toggle" starts on one
    # press and stops on the next, so your hands are free for the length of a
    # long dictation. "hybrid" is both, told apart by how long the chord is
    # down: tap it and the recording stays up until you press again, hold it
    # and it ends on release like push-to-talk always has.
    #
    # Hold stays the default because it is the only one of the three where an
    # accidental brush of the chord ends itself. In the other two it can leave a
    # recording running until you notice the pill has gone red.
    "activation": "hold",
    # Off until an API key is entered in Settings; without one there is nothing
    # to call and every transcript is typed exactly as transcribed.
    "cleanup_enabled": False,
    "cleanup_model": DEFAULT_CLEANUP_MODEL,
    # How hard a reasoning model thinks before correcting. See
    # CLEANUP_REASONING_CHOICES; ignored by models that don't reason.
    "cleanup_reasoning": DEFAULT_CLEANUP_REASONING,
    # "prose" cleans only what the focused window says is prose; "all" cleans
    # everything, including what you dictate into a terminal or editor.
    "cleanup_scope": "prose",
    # Context for the recognizer and the cleanup pass.
    "vocabulary": "",
    "cleanup_strength": "grammar",
    # TinyASR Hindi with inline English for mixed English and Hindi.
    "hinglish": False,
    "beam_size": 5,
    # "paste": clipboard + Ctrl+V, instant at any length and any script.
    # "type": ydotool key presses, slower but leaves the clipboard alone.
    "insert_method": "paste",
    # Group long dictations into short paragraphs for readability. Only ever
    # applied where Enter starts a new line — never in a chat window, where it
    # would send the message in pieces.
    "line_breaks": True,
    "spoken_language": "en",
    # Translation requires cleanup.
    "output_language": "",
    # Your own window rules: [{"match": "Company Mail", "surface": "email"}].
    # Checked before the built-in patterns in baatsun_context.
    "app_rules": [],
    # Spoken shortcuts: [{"trigger": "my signature", "text": "..."}]. Saying
    # the trigger on its own types the text exactly as saved.
    "snippets": [],
    # Taught mishearings: [{"heard": "ground mainly", "correct": "grant me
    # leave"}], replaced in every transcript before anything else runs.
    "corrections": [],
}

SPOKEN_LANGUAGE_CHOICES = ["en", "hi", "ur", "auto"]
OUTPUT_LANGUAGE_CHOICES = ["", "en", "hi", "ur"]

ACTIVATION_CHOICES = ["hold", "toggle", "hybrid"]
BEAM_SIZE_CHOICES = [1, 3, 5]
INSERT_METHOD_CHOICES = ["paste", "type"]
# label -> (primary key group, secondary key group), resolved to evdev
# keycodes by baatsun.py (which is the only side that has evdev installed).
HOTKEY_CHOICES = ["ctrl+super", "ctrl+alt", "alt+super", "ctrl+shift"]

def resolve_spoken_language(cfg):
    """The language code to decode in, or None to let the model detect it."""
    lang = cfg.get("spoken_language") or "en"
    if lang not in SPOKEN_LANGUAGE_CHOICES:
        return "en"
    return None if lang == "auto" else lang


def resolve_beam_size(cfg):
    try:
        beam = int(cfg.get("beam_size") or 5)
    except (TypeError, ValueError):
        return 5
    return max(1, min(beam, 10))


def _load_key(path, env_var):
    """Return a stored API key, or "" if none is set.

    The env var wins if it's in the environment, so an existing shell or
    systemd setup keeps working without retyping it into Settings.
    """
    from_env = os.environ.get(env_var, "").strip()
    if from_env:
        return from_env
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _save_key(path, key):
    """Write an API key 0600, or delete the file when given an empty string.

    Deliberately not a key in config.json: that file is rewritten wholesale by
    the Settings panel, gets read by two interpreters, and is the first thing
    anyone pastes into a bug report. A separate file can be locked down on its
    own and stays out of that blast radius.
    """
    os.makedirs(CONFIG_DIR, exist_ok=True)
    key = (key or "").strip()
    if not key:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    tmp_path = path + ".tmp"
    # A stale tmp file left by a crash keeps whatever mode it was created
    # with, and O_CREAT does not change it — remove it so the 0600 below holds.
    try:
        os.remove(tmp_path)
    except OSError:
        pass
    # Create with 0600 from the outset rather than chmod-ing afterwards, which
    # would leave the key briefly world-readable.
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    os.replace(tmp_path, path)


def load_api_key():
    """The OpenAI key, used by the cleanup pass."""
    return _load_key(API_KEY_PATH, "OPENAI_API_KEY")


def save_api_key(key):
    _save_key(API_KEY_PATH, key)


def load_stt_api_key():
    """The ElevenLabs key, used by the remote transcription backend."""
    return _load_key(STT_KEY_PATH, "ELEVENLABS_API_KEY")


def save_stt_api_key(key):
    _save_key(STT_KEY_PATH, key)


def resolve_stt_backend(cfg):
    """Which backend to transcribe with, falling back to local.

    A cloud backend selected without a key would leave the hotkey doing nothing
    but log a failure on every dictation. Falling back to local keeps dictation
    working; the GUI is what tells you the key is missing.
    """
    backend = cfg.get("stt_backend") or "local"
    if backend not in STT_BACKEND_CHOICES:
        return "local"
    if backend == "elevenlabs" and not load_stt_api_key():
        return "local"
    return backend


def cleanup_ready(cfg, api_key=None):
    """True when a cleanup pass should be attempted at all."""
    if not cfg.get("cleanup_enabled"):
        return False
    return bool(api_key if api_key is not None else load_api_key())


def safe_index(choices, value, default_index=0):
    """Index of value in choices, or default_index if it isn't there.

    Guards the GUI's ComboRow setup against a hand-edited config holding an
    off-list value, which would otherwise raise ValueError and stop the
    Settings window opening at all.
    """
    try:
        return choices.index(value)
    except ValueError:
        return default_index


# The parsed config file, kept only as long as the file itself is unchanged.
# Deliberately caches the *stored* dict rather than the merged result, so
# load_config() still builds a fresh dict per call and a caller that mutates
# what it got back cannot poison this.
_cache = {"key": None, "stored": None}


def _read_stored():
    """The parsed config file, re-read only when it has actually changed.

    load_config() is called far more often than the file changes: once per
    dictation, and once per focus change to classify the focused window — and
    the GNOME extension reports a focus change on every window *title* change,
    which in a browser is every keystroke in the address bar. A stat is enough
    to know whether the read and the parse are needed at all.

    Only ever raced by threads reading the same file, and the worst outcome of
    a race is a redundant read, so no lock.
    """
    try:
        st = os.stat(CONFIG_PATH)
    except OSError:
        _cache["key"] = None
        _cache["stored"] = None
        return None

    # Size and inode alongside mtime, so a restore that puts back an older file
    # with a preserved timestamp is still noticed.
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    if key == _cache["key"]:
        return _cache["stored"]

    try:
        with open(CONFIG_PATH) as f:
            stored = json.load(f)
    except (OSError, ValueError):
        stored = None
    _cache["key"] = key
    _cache["stored"] = stored
    return stored


def load_config():
    """Read the config file over the defaults, dropping keys we no longer use.

    """
    cfg = dict(DEFAULT_CONFIG)
    stored = _read_stored()
    if isinstance(stored, dict):
        cfg.update({k: v for k, v in stored.items() if k in DEFAULT_CONFIG})
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp_path = CONFIG_PATH + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp_path, CONFIG_PATH)
    # The stat key would catch this anyway; clearing it means a load in the
    # same process sees the write immediately rather than depending on it.
    _cache["key"] = None
    _cache["stored"] = None
