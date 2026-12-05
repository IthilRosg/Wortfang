"""German->Russian translation (plan 1.5, bug B10).

Default is fully local: opus-mt-tc-big-de-zle converted to CTranslate2 int8 (one instance per
process, ~0.25 s per line on CPU). The model silently drops sentences when fed several at once and
can cut a long input short, so a line is split into sentences, translated one by one, and re-run
with a larger limit when the output hit its length cap.

An online translator (DeepL) is available but never used unless the caller builds one: it sends the
dialogue text to a third party, so it must be an explicit opt-in (`Online`).
"""
from __future__ import annotations

import json
import re
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[\"„»(]?[A-ZÄÖÜ0-9])")


def split_sentences(text: str) -> list[str]:
    """Split a dialogue line into sentences ("Ach, egal! Ähm, nein." -> two parts)."""
    parts = _SENTENCE_END.split(" ".join(text.split()))
    return [p for p in (s.strip() for s in parts) if p]


class Translator(Protocol):
    name: str

    def translate(self, text: str) -> str: ...
    def translate_word(self, word: str) -> str: ...


class Local:
    """opus-mt-tc-big-de-zle via CTranslate2. Lazy: the model loads on first use."""
    name = "local"
    PREFIX = ">>rus<<"

    def __init__(self, model_dir: str | Path, threads: int = 4):
        self.model_dir = Path(model_dir)
        self.threads = threads
        self._lock = threading.Lock()
        self._tr = self._src = self._tgt = None

    FILES = ("model.bin", "shared_vocabulary.json", "source.spm", "target.spm", "config.json")

    def available(self) -> bool:
        """All model files are there (a download cut off near the end must not count as an installed model)."""
        return all((self.model_dir / n).is_file() for n in self.FILES)

    def _load(self) -> None:
        if self._tr is not None:
            return
        if not self.available():
            raise FileNotFoundError(f"translation model not found in {self.model_dir} (see tools/convert_model.py)")
        import ctranslate2
        import sentencepiece as spm
        tr = ctranslate2.Translator(str(self.model_dir), device="cpu", compute_type="int8",
                                    inter_threads=1, intra_threads=self.threads)
        src = spm.SentencePieceProcessor(str(self.model_dir / "source.spm"))
        tgt = spm.SentencePieceProcessor(str(self.model_dir / "target.spm"))
        self._tr, self._src, self._tgt = tr, src, tgt      # all or nothing: a failed load is retried next time

    def _run(self, sentence: str) -> str:
        tokens = [self.PREFIX] + self._src.encode(sentence, out_type=str) + ["</s>"]
        limit = min(512, max(48, 3 * len(tokens)))
        for _ in range(2):
            hyp = self._tr.translate_batch([tokens], beam_size=4, max_decoding_length=limit)[0].hypotheses[0]
            if len(hyp) < limit or limit >= 512:      # B10: output reached its cap -> it was cut off
                break
            limit = min(512, limit * 2)
        return self._tgt.decode(hyp)

    def translate(self, text: str) -> str:
        sentences = split_sentences(text)
        if not sentences:
            return ""
        with self._lock:
            self._load()
            return " ".join(self._run(s) for s in sentences)

    def translate_word(self, word: str) -> str:
        """Out-of-context guess for a single word or phrase; callers must mark it as automatic."""
        word = word.strip()
        if not word:
            return ""
        with self._lock:
            self._load()
            ru = self._run(word)
        ru = ru.rstrip(".!")
        return ru if word[:1].isupper() else ru[:1].lower() + ru[1:]


class Online:
    """DeepL (free or pro key). Opt-in only; text leaves the computer. Falls back to `fallback` on error."""
    name = "deepl"

    def __init__(self, api_key: str, *, free: bool | None = None, fallback: Translator | None = None,
                 post: Callable[[str, dict, dict], dict] | None = None):
        self.api_key = api_key
        free = api_key.endswith(":fx") if free is None else free
        self.url = f"https://api{'-free' if free else ''}.deepl.com/v2/translate"
        self.fallback = fallback
        self._post = post or self._http_post

    def _http_post(self, url: str, headers: dict, body: dict) -> dict:
        req = urllib.request.Request(url, json.dumps(body).encode(), {**headers, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.load(resp)

    def _call(self, text: str, **extra) -> str:
        body = {"text": [text], "source_lang": "DE", "target_lang": "RU", **extra}
        data = self._post(self.url, {"Authorization": f"DeepL-Auth-Key {self.api_key}"}, body)
        return data["translations"][0]["text"]

    def translate(self, text: str) -> str:
        try:
            return self._call(text)
        except Exception:
            if self.fallback is None:
                raise
            return self.fallback.translate(text)

    def translate_word(self, word: str) -> str:
        try:
            return self._call(word)
        except Exception:
            if self.fallback is None:
                raise
            return self.fallback.translate_word(word)
