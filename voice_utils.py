import asyncio
import os
import re
import subprocess
import tempfile
import speech_recognition as sr


UNITS = {
    "ноль": 0, "один": 1, "одна": 1, "одну": 1,
    "два": 2, "две": 2, "три": 3, "четыре": 4,
    "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
}
TEENS = {
    "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
    "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16,
    "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
}
TENS = {
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50,
    "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
}
HUNDREDS = {
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400,
    "пятьсот": 500, "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
}
THOUSANDS = {"тысяча", "тысячи", "тысяч", "тыща", "тыщи", "тыщ"}


def _parse_ru_number_tokens(tokens: list[str]) -> int | None:
    if not tokens:
        return None
    total = 0
    current = 0
    has_any = False

    for tok in tokens:
        w = tok.lower()
        if w in UNITS:
            current += UNITS[w]
            has_any = True
        elif w in TEENS:
            current += TEENS[w]
            has_any = True
        elif w in TENS:
            current += TENS[w]
            has_any = True
        elif w in HUNDREDS:
            # Разговорное "две триста" -> 2300
            if 1 <= current <= 9 and total == 0:
                total += current * 1000
                current = HUNDREDS[w]
            else:
                current += HUNDREDS[w]
            has_any = True
        elif w in THOUSANDS:
            mult = current if current > 0 else 1
            total += mult * 1000
            current = 0
            has_any = True

    return (total + current) if has_any else None


def normalize_spoken_numbers(text: str) -> str:
    text = re.sub(r"\bполторы\s+(?:тысячи|тыщи)\b", "1500", text, flags=re.IGNORECASE)
    text = re.sub(r"\bполтора\s+(?:тысячи|тыщи)\b", "1500", text, flags=re.IGNORECASE)

    all_num_words = set(UNITS) | set(TEENS) | set(TENS) | set(HUNDREDS) | THOUSANDS
    words = text.split()
    out: list[str] = []
    num_buf: list[str] = []

    for w in words:
        clean = re.sub(r"[^\wа-яА-ЯёЁ]", "", w).lower()
        if clean in all_num_words:
            num_buf.append(clean)
        else:
            if num_buf:
                val = _parse_ru_number_tokens(num_buf)
                if val is not None:
                    out.append(str(val))
                num_buf.clear()
            out.append(w)

    if num_buf:
        val = _parse_ru_number_tokens(num_buf)
        if val is not None:
            out.append(str(val))

    return " ".join(out)


def _convert_and_recognize_sync(ogg_path: str) -> str:
    fd, wav_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", ogg_path, "-ar", "16000", "-ac", "1", wav_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        recognizer = sr.Recognizer()
        with sr.AudioFile(wav_path) as source:
            audio = recognizer.record(source)
        return recognizer.recognize_google(audio, language="ru-RU")
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


async def transcribe_voice_ogg(ogg_path: str) -> str:
    return await asyncio.to_thread(_convert_and_recognize_sync, ogg_path)
