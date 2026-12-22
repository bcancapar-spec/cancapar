"""Ham HTML/PDF -> Markdown. markitdown birincil, yoksa/basarisizsa sade yedek."""
from __future__ import annotations

import asyncio
import html as _html
import io
import re


class ConvertError(Exception):
    pass


def _decode_html(raw: bytes) -> str:
    for enc in ("utf-8", "cp1254", "iso-8859-9"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


_MOJIBAKE = ("Ã", "Ä±", "Å\x9f", "챌", "캇", "체", "힊", "휓")


def _looks_mojibake(out: str, src: str) -> bool:
    """Donusturulmus metinde kaynakta olmayan tipik bozulma izleri varsa True."""
    return any(m in out and m not in src for m in _MOJIBAKE)


def _html_fallback(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = _html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _markitdown(raw: bytes, ext: str, mime: str, charset: str | None = None) -> str:
    from markitdown import MarkItDown  # ice aktarma gecikmeli: yoksa yedege duser

    md = MarkItDown()
    stream = io.BytesIO(raw)
    try:
        from markitdown import StreamInfo  # type: ignore

        res = md.convert_stream(stream, stream_info=StreamInfo(extension=ext, mimetype=mime, charset=charset))
    except ImportError:
        res = md.convert(stream)
    return res.text_content


def _convert_sync(raw: bytes, mime: str) -> str:
    mime = (mime or "").lower()
    if "html" in mime:
        text = _decode_html(raw)
        try:
            # Metni kendimiz cozduk ve utf-8'e cevirdik: charset'i ACIKCA bildir. Aksi halde markitdown
            # meta etiketi olmayan HTML'de yanlis kodlama secip Turkce karakterleri bozabilir.
            out = _markitdown(text.encode("utf-8"), ".html", "text/html", charset="utf-8")
            if out and out.strip() and not _looks_mojibake(out, text):
                return out
        except Exception:
            pass
        return _html_fallback(text)
    if "pdf" in mime:
        try:
            out = _markitdown(raw, ".pdf", "application/pdf")
        except Exception as e:  # noqa: BLE001
            raise ConvertError(f"PDF donusturulemedi ({type(e).__name__}).") from e
        if not out or not out.strip():
            raise ConvertError("PDF'den metin cikarilamadi (taranmis goruntu olabilir; OCR gerekir).")
        return out
    raise ConvertError(f"Desteklenmeyen icerik turu: {mime!r}")


async def to_markdown(raw: bytes, mime: str) -> str:
    """Agir donusumleri olay dongusunu bloke etmemek icin ayri thread'de calistirir."""
    return await asyncio.to_thread(_convert_sync, raw, mime)
