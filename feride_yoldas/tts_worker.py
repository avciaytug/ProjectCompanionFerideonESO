"""Ses işçisi: FerIDE'nin Python ortamında çalışır (torch, ema-lightning, trnorm orada kurulu).

stdin'den satır satır JSON alır: {"id": "...", "metin": "...", "hiz": 1.0, "cikti": "C:/.../x.wav"}
stdout'a {"id": "...", "ok": true, "yol": "..."} yazar. Model bir kez yüklenir.

Motorlar: "ahenk" (kadın sesi Ahenk Cep) ve "piper" (yalnızca tr_TR-dfki-medium erkek sesi).
Piper'ın "fahrettin" ve "fettah" sesleri kesinlikle kullanılmaz.
"""
from __future__ import annotations

import argparse
import json
import sys
import wave

BANNED = ("fahrettin", "fettah")


def _write_wav(path, audio, sr):
    import numpy as np

    data = np.clip(np.asarray(audio, dtype="float32"), -1.0, 1.0)
    pcm = (data * 32767.0).astype("<i2").tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--motor", choices=["ahenk", "piper"], default="ahenk")
    ap.add_argument("--ahenk", default="")
    ap.add_argument("--piper", default="")
    args = ap.parse_args()

    if args.motor == "piper":
        model = args.piper
        if any(b in model.lower() for b in BANNED):
            print(json.dumps({"ok": False, "hata": "Bu Piper sesi kullanılmaz"}), flush=True)
            return 2
        from piper import PiperVoice  # type: ignore

        voice = PiperVoice.load(model)

        def say(text, speed):
            import numpy as np

            chunks = [c.audio_float_array for c in voice.synthesize(text)]
            audio = np.concatenate(chunks) if chunks else np.zeros(1, dtype="float32")
            return audio, voice.config.sample_rate
    else:
        sys.path.insert(0, args.ahenk)
        from ahenk_cep import AhenkCep  # type: ignore

        tts = AhenkCep(f"{args.ahenk}/student.pt", f"{args.ahenk}/decoder.pt")

        def say(text, speed):
            return tts.say(text, speed=speed)

    print(json.dumps({"hazir": True}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            audio, sr = say(req["metin"], float(req.get("hiz", 1.0)))
            _write_wav(req["cikti"], audio, sr)
            print(json.dumps({"id": req.get("id"), "ok": True, "yol": req["cikti"]}), flush=True)
        except Exception as e:  # noqa: BLE001
            print(json.dumps({"id": (req or {}).get("id") if isinstance(locals().get("req"), dict) else None,
                              "ok": False, "hata": str(e)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
