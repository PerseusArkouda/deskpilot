import json
import sys
from faster_whisper import WhisperModel

_MODELS = {}

def get_model(name: str):
    key = name or "small"
    if key not in _MODELS:
        _MODELS[key] = WhisperModel(key, device="cpu", compute_type="int8", cpu_threads=2)
    return _MODELS[key]

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
        model = get_model(req.get("model") or "small")
        lang = (req.get("language") or "").strip() or None
        if lang == "auto":
            lang = None
        segments, _ = model.transcribe(req["wav_path"], language=lang, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments if s.text).strip()
        sys.stdout.write(json.dumps({"text": text}, ensure_ascii=True) + "\n")
        sys.stdout.flush()
    except Exception as exc:
        sys.stdout.write(json.dumps({"error": str(exc)}, ensure_ascii=True) + "\n")
        sys.stdout.flush()
