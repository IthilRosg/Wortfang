"""German speech through the offline Windows (SAPI) voices (plan 3.3).

Uses PowerShell's System.Speech, so nothing is bundled and nothing goes online. Without a German voice
`Speaker.available` is False and `speak` does nothing; `HINT` tells the user how to install one.
The text travels in an environment variable, never inside the command line.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading

log = logging.getLogger("wortfang.speech")

HINT = ("Немецкий голос не найден. Установите его: Параметры → Время и язык → Язык и регион → "
        "Добавить язык → Deutsch → отметить «Преобразование текста в речь», затем перезапустите Wortfang.")

_LIST = ("Add-Type -AssemblyName System.Speech; "
         "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
         "ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name }")
_SAY = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.SelectVoice($env:WF_VOICE); $s.Rate = [int]$env:WF_RATE; $s.Speak($env:WF_TEXT)")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _powershell(script: str) -> list[str]:
    return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]


def german_voices() -> list[str]:
    """Names of installed voices whose culture is German; [] when none or when SAPI is unavailable."""
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(_powershell(_LIST), capture_output=True, text=True, timeout=20,
                             creationflags=_NO_WINDOW, encoding="utf-8", errors="replace").stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not list voices: %s", e)
        return []
    return parse_voices(out)


def parse_voices(listing: str) -> list[str]:
    """Voice names from 'Name|culture' lines, German cultures only (de, de-DE, de-AT, de-CH)."""
    names = []
    for line in listing.splitlines():
        name, _, culture = line.strip().partition("|")
        if name and (culture.lower() == "de" or culture.lower().startswith("de-")):
            names.append(name)
    return names


class Speaker:
    """Speaks German phrases one at a time; a new phrase cuts off the previous one."""

    def __init__(self, voices: list[str] | None = None, rate: int = -1):
        self.voices = german_voices() if voices is None else voices
        self.rate = rate
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return bool(self.voices)

    def speak(self, text: str) -> bool:
        """Start speaking `text` in the background. Returns False when there is no voice or nothing to say."""
        text = " ".join(text.split())
        if not self.available or not text:
            return False
        env = dict(os.environ, WF_TEXT=text, WF_VOICE=self.voices[0], WF_RATE=str(self.rate))
        with self._lock:
            self.stop()
            try:
                self._proc = subprocess.Popen(_powershell(_SAY), env=env, creationflags=_NO_WINDOW,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as e:
                log.warning("speech failed: %s", e)
                return False
        return True

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.kill()
