import base64
import os
import re
import struct
import urllib.request
import urllib.error
import json
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

app = FastAPI(title="SazOqu Gemini TTS")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

EMOTION_STYLES = {
    "sagynysh": "Read in pure native Kazakh with no foreign accent, slowly, softly, and with deep poetic longing and melancholy.",
    "zhiger": "Read in pure native Kazakh with no foreign accent, with strong, passionate, inspiring orator energy and clear emphasis.",
    "naziktik": "Read in pure native Kazakh with no foreign accent, warmly, gently, and tenderly like lyrical love poetry.",
    "sybyr": "Read in pure native Kazakh with no foreign accent, in a quiet, intimate, hushed whisper with calm poetic pauses.",
    "teren_oi": "Read in pure native Kazakh with no foreign accent, calmly, deeply, and thoughtfully with philosophical weight.",
    "quanysh": "Read in pure native Kazakh with no foreign accent, brightly, warmly, and joyfully with uplifting rhythm.",
}

ALLOWED_VOICES = {"Charon", "Puck", "Sulafat", "Kore"}


class TtsRequest(BaseModel):
    text: str
    voice: str = "Charon"
    emotion: str = "teren_oi"
    rate: float = 0.92
    model: str = "gemini-3.8-flash-tts"
    multi_stanza: bool = False


def wrap_pcm_as_wav(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    num_channels = 1
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * (bits_per_sample // 8)
    block_align = num_channels * (bits_per_sample // 8)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm_bytes),
        b"WAVE",
        b"fmt ",
        16,
        1,
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        len(pcm_bytes),
    )
    return header + pcm_bytes


def call_gemini_tts(api_key: str, model: str, text: str, style: str, voice: str):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": text,
                        "speechMetadata": {"style": style},
                    }
                ],
            }
        ],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice}
                }
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    parts = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [])
    )
    audio_part = next((p for p in parts if "inlineData" in p and p["inlineData"].get("data")), None)
    if not audio_part:
        raise RuntimeError("Gemini аудио қайтармады")

    mime = (audio_part["inlineData"].get("mimeType") or "audio/wav").lower()
    raw_bytes = base64.b64decode(audio_part["inlineData"]["data"])
    if "l16" in mime or "pcm" in mime:
        m = re.search(r"rate=(\d+)", mime)
        sr = int(m.group(1)) if m else 24000
        return wrap_pcm_as_wav(raw_bytes, sr), "audio/wav"
    return raw_bytes, mime


@app.get("/")
async def serve_index():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(os.path.join(BASE_DIR, "manifest.json"))


@app.get("/icon.svg")
async def serve_icon():
    return FileResponse(os.path.join(BASE_DIR, "icon.svg"), media_type="image/svg+xml")


@app.post("/api/tts")
async def synthesize_gemini(req: TtsRequest):
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Render баптауында GEMINI_API_KEY қосылмаған",
        )

    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Мәтін бос")

    voice = req.voice if req.voice in ALLOWED_VOICES else "Charon"
    base_style = EMOTION_STYLES.get(req.emotion, EMOTION_STYLES["teren_oi"])
    pace_hint = (
        " Pace: slow and measured."
        if req.rate < 0.88
        else " Pace: energetic."
        if req.rate > 1.05
        else ""
    )
    stanza_hint = (
        " Pause naturally between stanzas and shift emotional tone to match the meaning of each Kazakh stanza."
        if req.multi_stanza
        else ""
    )
    style = base_style + stanza_hint + pace_hint

    primary_model = req.model if req.model in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts") else "gemini-3.8-flash-tts"
    alt_model = "gemini-3.8-flash-lite-tts" if primary_model == "gemini-3.8-flash-tts" else "gemini-3.8-flash-tts"

    try:
        audio_bytes, mime = call_gemini_tts(api_key, primary_model, text, style, voice)
        return Response(content=audio_bytes, media_type=mime)
    except urllib.error.HTTPError as err:
        if err.code == 429:
            try:
                audio_bytes, mime = call_gemini_tts(api_key, alt_model, text, style, voice)
                return Response(content=audio_bytes, media_type=mime)
            except urllib.error.HTTPError as err2:
                raise HTTPException(status_code=err2.code, detail=f"Gemini HTTP {err2.code}")
        raise HTTPException(status_code=err.code, detail=f"Gemini HTTP {err.code}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
