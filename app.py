import base64
import json
import os
import re
import struct
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

app = FastAPI(title="SazOqu Kazakh Poetic TTS")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

EMOTION_STYLES = {
    "sagynysh": "Read in pure native Kazakh with no foreign accent, slowly, softly, and with deep poetic longing and melancholy.",
    "zhiger": "Read in pure native Kazakh with no foreign accent, with strong, passionate, inspiring orator energy and clear emphasis.",
    "naziktik": "Read in pure native Kazakh with no foreign accent, warmly, gently, and tenderly like lyrical love poetry.",
    "sybyr": "Read in pure native Kazakh with no foreign accent, in a quiet, intimate, hushed whisper with calm poetic pauses.",
    "teren_oi": "Read in pure native Kazakh with no foreign accent, calmly, deeply, and thoughtfully with philosophical weight.",
    "quanysh": "Read in pure native Kazakh with no foreign accent, brightly, warmly, and joyfully with uplifting rhythm.",
}

ALLOWED_VOICES = {"Charon", "Fenrir", "Puck", "Sulafat", "Kore", "Aoede"}

KZ_MONTHS = {
    1: "қаңтар", 2: "ақпан", 3: "наурыз", 4: "сәуір", 5: "мамыр", 6: "маусым",
    7: "шілде", 8: "тамыз", 9: "қыркүйек", 10: "қазан", 11: "қараша", 12: "желтоқсан",
}

KZ_ORDINAL_DAYS = {
    1: "бірінші", 2: "екінші", 3: "үшінші", 4: "төртінші", 5: "бесінші",
    6: "алтыншы", 7: "жетінші", 8: "сегізінші", 9: "тоғызыншы", 10: "оныншы",
    11: "он бірінші", 12: "он екінші", 13: "он үшінші", 14: "он төртінші", 15: "он бесінші",
    16: "он алтыншы", 17: "он жетінші", 18: "он сегізінші", 19: "он тоғызыншы", 20: "жиырмасыншы",
    21: "жиырма бірінші", 22: "жиырма екінші", 23: "жиырма үшінші", 24: "жиырма төртінші", 25: "жиырма бесінші",
    26: "жиырма алтыншы", 27: "жиырма жетінші", 28: "жиырма сегізінші", 29: "жиырма тоғызыншы", 30: "отызыншы",
    31: "отыз бірінші",
}

KZ_UNITS = {1: "бір", 2: "екі", 3: "үш", 4: "төрт", 5: "бес", 6: "алты", 7: "жеті", 8: "сегіз", 9: "тоғыз"}
KZ_TENS = {10: "он", 20: "жиырма", 30: "отыз", 40: "қырық", 50: "елу", 60: "алпыс", 70: "жетпіс", 80: "сексен", 90: "тоқсан"}


def kz_year_ordinal(year_num: int) -> str:
    if year_num < 100:
        year_num = 2000 + year_num if year_num <= 40 else 1900 + year_num
    parts = []
    thousands = year_num // 1000
    rem = year_num % 1000
    if thousands == 1:
        parts.append("мың")
    elif thousands > 1:
        parts.append(f"{KZ_UNITS[thousands]} мың")
    hundreds = rem // 100
    rem = rem % 100
    if hundreds == 1:
        parts.append("жүз")
    elif hundreds > 1:
        parts.append(f"{KZ_UNITS[hundreds]} жүз")
    tens = (rem // 10) * 10
    units = rem % 10
    if tens and units:
        parts.append(f"{KZ_TENS[tens]} {KZ_ORDINAL_DAYS[units]}")
    elif tens:
        tens_ord = {
            10: "оныншы", 20: "жиырмасыншы", 30: "отызыншы", 40: "қырқыншы",
            50: "елуінші", 60: "алпысыншы", 70: "жетпісінші", 80: "сексенінші", 90: "тоқсаныншы",
        }
        parts.append(tens_ord[tens])
    elif units:
        parts.append(KZ_ORDINAL_DAYS[units])
    elif parts:
        parts[-1] = parts[-1] + "ыншы"
    return " ".join(parts) + " жыл"


def normalize_kazakh_dates(text: str) -> str:
    def repl_full(m):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{KZ_ORDINAL_DAYS[d]} {KZ_MONTHS[mo]}, {kz_year_ordinal(y)}"
        return m.group(0)

    text = re.sub(r"\b(\d{1,2})[./](\d{1,2})(?:[./]|\s+)(\d{2,4})\b", repl_full, text)

    def repl_short(m):
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{KZ_ORDINAL_DAYS[d]} {KZ_MONTHS[mo]}"
        return m.group(0)

    text = re.sub(r"\b(\d{1,2})[./](\d{1,2})\b", repl_short, text)
    return text


def format_kz_limit_reset(err_body: str) -> str:
    almaty_tz = timezone(timedelta(hours=5))
    now_almaty = datetime.now(almaty_tz)

    reset_dt = None
    wait_parts = []

    m = re.search(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", err_body or "", re.IGNORECASE)
    if m and any(m.groups()):
        hrs = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = int(float(m.group(3) or 0))
        total_sec = hrs * 3600 + mins * 60 + secs
        if total_sec > 0:
            reset_dt = now_almaty + timedelta(seconds=total_sec)
            if hrs > 0:
                wait_parts.append(f"{hrs} сағат")
            if mins > 0:
                wait_parts.append(f"{mins} минут")
            if not wait_parts:
                wait_parts.append(f"{max(1, secs)} секунд")

    if reset_dt is None:
        reset_dt = now_almaty.replace(hour=13, minute=0, second=0, microsecond=0)
        if now_almaty >= reset_dt:
            reset_dt += timedelta(days=1)
        diff_sec = int((reset_dt - now_almaty).total_seconds())
        hrs = diff_sec // 3600
        mins = (diff_sec % 3600) // 60
        if hrs > 0:
            wait_parts.append(f"{hrs} сағат")
        if mins > 0:
            wait_parts.append(f"{mins} минут")

    day_diff = (reset_dt.date() - now_almaty.date()).days
    if day_diff == 0:
        day_word = "бүгін"
    elif day_diff == 1:
        day_word = "ертең"
    else:
        day_word = f"{day_diff} күннен кейін"

    date_str = f"{reset_dt.day} {KZ_MONTHS[reset_dt.month]} ({day_word}), сағат {reset_dt.strftime('%H:%M')}"
    wait_str = " ".join(wait_parts) if wait_parts else "бірнеше минут"
    return f"Күндік тегін лимит толды. Қайта қосылатын уақыты: {date_str} шамасында ({wait_str} қалды)."


class TtsRequest(BaseModel):
    text: str
    voice: str = "Charon"
    emotion: str = "teren_oi"
    rate: float = 0.90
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


def call_gemini_tts(api_key: str, text: str, style: str, voice: str):
    model = "gemini-3.8-flash-tts"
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

    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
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
    raw_keys = (os.environ.get("GEMINI_API_KEY") or "").strip()
    api_keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    if not api_keys:
        raise HTTPException(status_code=500, detail="Render Environment ішінде GEMINI_API_KEY қосылмаған")

    text = normalize_kazakh_dates((req.text or "").strip())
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
    sh_hint = " Pronounce Kazakh letters distinctly, especially keeping 'ш' (sh) clearly separate from 'с' (s)."
    full_style = base_style + stanza_hint + pace_hint + sh_hint

    last_status = 500
    last_detail = "Аудио қатесі"
    for api_key in api_keys:
        try:
            audio_bytes, mime = call_gemini_tts(api_key, text, full_style, voice)
            return Response(content=audio_bytes, media_type=mime)
        except urllib.error.HTTPError as err:
            last_status = err.code
            raw_err = ""
            try:
                raw_err = err.read().decode("utf-8", errors="ignore")
            except Exception:
                pass
            if err.code == 429:
                last_detail = format_kz_limit_reset(raw_err)
                continue
            raise HTTPException(status_code=err.code, detail=f"Gemini HTTP {err.code}")
        except Exception as exc:
            last_status = 500
            last_detail = str(exc)

    raise HTTPException(status_code=last_status, detail=last_detail)
