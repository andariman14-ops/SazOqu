import os
from typing import List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
import edge_tts

app = FastAPI(title="SazOqu Kazakh Expressive TTS")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

EMOTION_PROSODY = {
    "sagynysh": {"pitch": "-6Hz", "volume": "-5%"},
    "zhiger": {"pitch": "+6Hz", "volume": "+12%"},
    "naziktik": {"pitch": "+3Hz", "volume": "-8%"},
    "sybyr": {"pitch": "-8Hz", "volume": "-22%"},
    "teren_oi": {"pitch": "-4Hz", "volume": "+0%"},
    "quanysh": {"pitch": "+8Hz", "volume": "+8%"},
}

ALLOWED_VOICES = {
    "kk-KZ-DauletNeural",
    "kk-KZ-AigulNeural",
}


class TtsRequest(BaseModel):
    text: str
    voice: str = "kk-KZ-DauletNeural"
    emotion: str = "teren_oi"
    rate: float = 0.92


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
async def synthesize_kazakh(req: TtsRequest):
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Мәтін бос болмауы керек")

    voice = req.voice if req.voice in ALLOWED_VOICES else "kk-KZ-DauletNeural"
    emo = EMOTION_PROSODY.get(req.emotion, EMOTION_PROSODY["teren_oi"])

    clamped_rate = max(0.7, min(1.3, float(req.rate or 1.0)))
    rate_pct = int(round((clamped_rate - 1.0) * 100))
    rate_str = f"{rate_pct:+d}%"

    try:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate_str,
            pitch=emo["pitch"],
            volume=emo["volume"],
        )
        chunks = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])

        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            raise RuntimeError("Аудио бос қайтты")

        return Response(content=audio_bytes, media_type="audio/mpeg")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"TTS қатесі: {exc}")
