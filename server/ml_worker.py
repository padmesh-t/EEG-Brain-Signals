import sys
import os
import json
import base64
import tempfile

# Ensure project root is on sys.path so `import train` works
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

os.chdir(ROOT_DIR)

MODEL_DIR = os.path.join(ROOT_DIR, "models")
FEATURE_COLUMNS = [
    "alpha", "beta", "theta", "delta", "gamma",
    "variance", "signal_quality",
    "alpha_beta_ratio", "theta_beta_ratio",
    "high_freq_power", "low_freq_power",
]

_cached_model = None
_cached_le = None
_cached_mtime = None


def load_model():
    global _cached_model, _cached_le, _cached_mtime
    model_path = os.path.join(MODEL_DIR, "emotion_model.pkl")
    le_path = os.path.join(MODEL_DIR, "label_encoder.pkl")

    if not os.path.exists(model_path):
        _cached_model = None
        _cached_le = None
        _cached_mtime = None
        return None, None

    mtime = os.path.getmtime(model_path)
    if _cached_model is not None and _cached_mtime == mtime:
        return _cached_model, _cached_le

    import joblib
    model = joblib.load(model_path)
    le = joblib.load(le_path) if os.path.exists(le_path) else None
    _cached_model = model
    _cached_le = le
    _cached_mtime = mtime
    return model, le


def handle_health():
    try:
        model, _ = load_model()
        return {"model_loaded": model is not None}
    except Exception as e:
        return {"model_loaded": False, "error": str(e)}


def handle_predict(features):
    model, le = load_model()
    if model is None:
        return {"emotion": "unknown", "confidence": 0, "model_loaded": False}

    import numpy as np
    import pandas as pd

    alpha = float(features.get("alpha", 0))
    beta = float(features.get("beta", 0))
    theta = float(features.get("theta", 0))
    delta = float(features.get("delta", 0))
    gamma = float(features.get("gamma", 0))
    variance = float(features.get("variance", 0))
    signal_quality = float(features.get("signal_quality", 0))

    alpha_beta_ratio = alpha / (beta + 0.1)
    theta_beta_ratio = theta / (beta + 0.1)
    high_freq_power = beta + gamma
    low_freq_power = alpha + theta

    X = pd.DataFrame([[
        alpha, beta, theta, delta, gamma,
        variance, signal_quality,
        alpha_beta_ratio, theta_beta_ratio,
        high_freq_power, low_freq_power,
    ]], columns=FEATURE_COLUMNS)

    pred = model.predict(X)[0]
    proba = model.predict_proba(X)[0]

    if isinstance(pred, (int, np.integer)) and le is not None:
        emotion = str(le.inverse_transform([pred])[0])
    else:
        emotion = str(pred)

    confidence = round(float(max(proba)) * 100, 1)
    return {"emotion": emotion, "confidence": confidence, "model_loaded": True}


def handle_train():
    global _cached_model, _cached_le, _cached_mtime
    import train
    result = train.train_model()
    _cached_model = None
    _cached_le = None
    _cached_mtime = None
    return result


def handle_tts(text):
    from piper import PiperVoice
    voice = PiperVoice.load("en_US-amy-medium.onnx")
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = f.name
        voice.synthesize(text, tmp_path)
        with open(tmp_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("ascii")
        return {"audio_base64": audio_b64}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def main():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            cmd = req.get("cmd")

            if cmd == "health":
                res = handle_health()
            elif cmd == "predict":
                res = handle_predict(req.get("features", {}))
            elif cmd == "train":
                res = handle_train()
            elif cmd == "tts":
                res = handle_tts(req.get("text", ""))
            else:
                raise ValueError(f"Unknown command: {cmd}")

            sys.stdout.write(json.dumps({"id": req_id, "ok": True, "result": res}) + "\n")
            sys.stdout.flush()
        except Exception as e:
            sys.stdout.write(json.dumps({"id": req_id, "ok": False, "error": str(e)}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
