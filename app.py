import base64
import json
import os
import re
import struct
import urllib.error
import urllib.request
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

app = FastAPI(title="SazOqu Kazakh Poetic TTS")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

VOICE_PERSONAS = {
    "Charon": "You are a deeply resonant, soulful male Kazakh stage poetry reciter (көркемсөз шебері).",
    "Fenrir": "You are a mature, dramatic, grounded male Kazakh narrator with rich baritone gravity.",
    "Puck": "You are an expressive, passionate young male Kazakh reciter with vivid emotional clarity.",
    "Sulafat": "You are a warm, tender, heartfelt female Kazakh poetry reciter with gentle lyrical depth.",
    "Kore": "You are a clear, poised, deeply expressive female Kazakh narrator and literary reader.",
    "Aoede": "You are a calm, intimate, reflective female Kazakh reciter with soft poetic phrasing.",
}

EMOTION_STYLES = {
    "sagynysh": (
        "Deliver in pure, authentic native Kazakh with zero foreign accent. "
        "Tone: deep longing, tender grief, and heartfelt melancholy. "
        "Speak unhurriedly, savoring every Kazakh syllable clearly without swallowing word endings. "
        "Use natural human breaths, gentle pauses at commas and ellipses, and lingering silence between stanzas."
    ),
    "zhiger": (
        "Deliver in pure, authentic native Kazakh with zero foreign accent. "
        "Tone: passionate, proud, inspiring, and resolute. "
        "Use crisp articulation, dynamic vocal rise on key words and exclamations, and confident poetic rhythm."
    ),
    "naziktik": (
        "Deliver in pure, authentic native Kazakh with zero foreign accent. "
        "Tone: warm, affectionate, soft, and lyrical like intimate love poetry. "
        "Let the voice flow smoothly with gentle warmth, soft breaths, and delicate pauses at line endings."
    ),
    "sybyr": (
        "Deliver in pure, authentic native Kazakh with zero foreign accent. "
        "Tone: quiet, hushed, intimate near-whisper, deeply atmospheric and reflective. "
        "Keep the pace slow and unhurried with soft breaths and meaningful pauses."
    ),
    "teren_oi": (
        "Deliver in pure, authentic native Kazakh with zero foreign accent. "
        "Tone: calm, philosophical, weighty, and deeply thoughtful. "
        "Articulate every word cleanly, lift intonation naturally on rhetorical questions, and leave deliberate pauses for reflection."
    ),
    "quanysh": (
        "Deliver in pure, authentic native Kazakh with zero foreign accent. "
        "Tone: bright, uplifting, warm, and genuinely joyful. "
        "Read with lively natural cadence, clear smiles in the voice, and expressive poetic flow."
    ),
}

ARTICULATION_RULES = (
    "Pronounce all Kazakh letters (ә, і, ң, ғ, ү, ұ, қ, ө, һ) naturally and distinctly. "
    "Pay special phonetic care to clearly separate Kazakh 'ш' (/ʃ/, sh) from 'с' (/s/, s): "
    "never turn 'ш' into 'с' in words like шаршап, шын, көше, құшақ, ұшқан, шаңырақ, жасқанбай. "
    "Never rush or slur emotional words. Follow punctuation carefully: brief breath at line breaks, "
    "clear 0.8-second pause between stanzas, longer emotional pause at ellipses (...), "
    "natural rising inflection on questions (?), and heartfelt emphasis on climactic lines."
)


class TtsRequest(BaseModel):
    text: str
    voice: str = "Charon"
    emotion: str = "teren_oi"
    rate: float = 0.90
    model: str = "gemini-3.8-flash-tts"
    multi_stanza: bool = False
    stanza_emotions: list = []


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
    with urllib.request.urlopen(req, timeout=110) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    parts = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [])
    )
    audio_part = next((p for p in parts if "inlineData" in p and p["inlineData"].get("data")), None)
    if not audio_part:
        raise RuntimeError("Аудио қайтарылмады")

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
            detail="Render Environment ішінде GEMINI_API_KEY қосылмаған",
        )

    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Мәтін бос")

    voice = req.voice if req.voice in VOICE_PERSONAS else "Charon"
    persona = VOICE_PERSONAS[voice]
    base_style = EMOTION_STYLES.get(req.emotion, EMOTION_STYLES["teren_oi"])

    pace_hint = (
        " Overall pacing: slow, unhurried, and deeply expressive."
        if req.rate < 0.88
        else " Overall pacing: lively, energetic, and strong."
        if req.rate > 1.05
        else " Overall pacing: natural, measured poetic cadence."
    )

    stanza_arc = ""
    if req.multi_stanza:
        stanza_arc = (
            " This is a multi-stanza Kazakh work: shift your emotional tone, volume, and breath organically "
            "from stanza to stanza to match the inner meaning of each stanza, pausing calmly between stanzas."
        )
        if req.stanza_emotions:
            arc_desc = ", ".join(str(x) for x in req.stanza_emotions[:24])
            stanza_arc += f" Emotional progression across stanzas: {arc_desc}."

    full_style = f"{persona} {base_style} {ARTICULATION_RULES}{stanza_arc}{pace_hint}"

    primary_model = (
        req.model
        if req.model in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
        else "gemini-3.8-flash-tts"
    )
    alt_model = (
        "gemini-3.8-flash-lite-tts"
        if primary_model == "gemini-3.8-flash-tts"
        else "gemini-3.8-flash-tts"
    )

    try:
        audio_bytes, mime = call_gemini_tts(api_key, primary_model, text, full_style, voice)
        return Response(content=audio_bytes, media_type=mime)
    except urllib.error.HTTPError as err:
        if err.code == 429:
            try:
                audio_bytes, mime = call_gemini_tts(api_key, alt_model, text, full_style, voice)
                return Response(content=audio_bytes, media_type=mime)
            except urllib.error.HTTPError as err2:
                raise HTTPException(status_code=err2.code, detail=f"Gemini HTTP {err2.code}")
        raise HTTPException(status_code=err.code, detail=f"Gemini HTTP {err.code}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
