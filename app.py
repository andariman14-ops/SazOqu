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

# Kazakh date-to-words normalizer so every voice reads 14.10.26, 14.12, 14.10.2026 cleanly in Kazakh
KZ_MONTHS = {
    1: "қаңтар",
    2: "ақпан",
    3: "наурыз",
    4: "сәуір",
    5: "мамыр",
    6: "маусым",
    7: "шілде",
    8: "тамыз",
    9: "қыркүйек",
    10: "қазан",
    11: "қараша",
    12: "желтоқсан",
}

KZ_ORDINAL_DAYS = {
    1: "бірінші", 2: "екінші", 3: "үшінші", 4: "төртінші", 5: "бесінші",
    6: "алтыншы", 7: "жетінші", 8: "сегізінші", 9: "тоғызыншы", 10: "оныншы",
    11: "он бірінші", 12: "он екінші", 13: "он үшінші", 14: "он төртінші", 15: "он бесінші",
    16: "он алтыншы", 17: "он жетінші", 18: "он сегізінші", 19: "он тоғызыншы", 20: "жиырмасыншы",
    21: "жиырма бірінші", 22: "жиырма екінші", 23: "жиырма үшінші", 24: "жиырма төртінші", 25: "жиырма бесінші",
    26: "жиырма алтыншы", 27: "жиырма жетінші", 28: "жиырма сегізінші", 29: "жиырма тоғызынші", 30: "отызыншы",
    31: "отыз бірінші",
}

KZ_UNITS = {1: "бір", 2: "екі", 3: "үш", 4: "төрт", 5: "бес", 6: "алты", 7: "жеті", 8: "сегіз", 9: "тоғыз"}
KZ_TENS = {10: "он", 20: "жиырма", 30: "отыз", 40: "қырық", 50: "елу", 60: "алпыс", 70: "жетпіс", 80: "сексен", 90: "тоқсан"}
KZ_ORDINAL_ENDINGS = {
    0: "ыншы", 1: "інші", 2: "інші", 3: "інші", 4: "інші",
    5: "інші", 6: "ыншы", 7: "інші", 8: "інші", 9: "ыншы",
}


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
    else:
        if parts:
            parts[-1] = parts[-1] + "ыншы"
    return " ".join(parts) + " жыл"


def normalize_kazakh_dates(text: str) -> str:
    # Full dates: 14.10.2026, 14.10.26, 14.10 26, 14/10/2026
    def repl_full(m):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{KZ_ORDINAL_DAYS[d]} {KZ_MONTHS[mo]}, {kz_year_ordinal(y)}"
        return m.group(0)

    text = re.sub(r"\b(\d{1,2})[./](\d{1,2})(?:[./]|\s+)(\d{2,4})\b", repl_full, text)

    # Short dates: 14.12 or 14/12
    def repl_short(m):
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{KZ_ORDINAL_DAYS[d]} {KZ_MONTHS[mo]}"
        return m.group(0)

    text = re.sub(r"\b(\d{1,2})[./](\d{1,2})\b", repl_short, text)
    return text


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


def format_kz_limit_reset(err_body: str) -> str:
    almaty_tz = timezone(timedelta(hours=5))
    now_almaty = datetime.now(almaty_tz)

    # Parse Google's "Please retry in 10h21m41s" or "retry in 42.5s"
    m = re.search(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", err_body or "", re.IGNORECASE)
    if m and any(m.groups()):
        hrs = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = int(float(m.group(3) or 0))
        total_sec = hrs * 3600 + mins * 60 + secs
        if total_sec > 0:
            reset_dt = now_almaty + timedelta(seconds=total_sec)
            reset_clock = reset_dt.strftime("%H:%M")
            parts = []
            if hrs > 0:
                parts.append(f"{hrs} сағат")
            if mins > 0:
                parts.append(f"{mins} минут")
            if not parts:
                parts.append(f"{max(1, secs)} секунд")
            wait_str = " ".join(parts)
            return f"Тегін лимит толды. Шамамен {wait_str} ішінде жаңарады (Алматы уақытымен {reset_clock} шамасында)."

    # Fallback: next 13:00 Almaty time (00:00 Pacific Time daily quota reset)
    next_reset = now_almaty.replace(hour=13, minute=0, second=0, microsecond=0)
    if now_almaty >= next_reset:
        next_reset += timedelta(days=1)
    diff = next_reset - now_almaty
    hrs = diff.seconds // 3600
    mins = (diff.seconds % 3600) // 60
    return f"Күндік тегін лимит толды. Лимит {hrs} сағат {mins} минуттан кейін жаңарады (Алматы уақытымен 13:00 шамасында)."


@app.post("/api/tts")
async def synthesize_gemini(req: TtsRequest):
    raw_keys = (os.environ.get("GEMINI_API_KEY") or "").strip()
    api_keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    if not api_keys:
        raise HTTPException(
            status_code=500,
            detail="Render Environment ішінде GEMINI_API_KEY қосылмаған",
        )

    text = normalize_kazakh_dates((req.text or "").strip())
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

    last_status = 500
    last_detail = "Аудио қатесі"
    for api_key in api_keys:
        for model in (primary_model, alt_model):
            try:
                audio_bytes, mime = call_gemini_tts(api_key, model, text, full_style, voice)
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
                last_detail = f"Gemini HTTP {err.code}"
                raise HTTPException(status_code=err.code, detail=last_detail)
            except Exception as exc:
                last_status = 500
                last_detail = str(exc)
                break

    raise HTTPException(status_code=last_status, detail=last_detail)
