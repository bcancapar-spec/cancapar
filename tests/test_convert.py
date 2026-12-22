import pytest

from hukuk_mcp.convert import ConvertError, to_markdown

HTML = "<html><body><h1>KARAR</h1><p>Türkçe karakterler: ığüşöçİĞÜŞÖÇ.</p><table><tr><td>a</td><td>b</td></tr></table></body></html>".encode("utf-8")
HTML_CP1254 = "<html><body><p>şğıİ çö</p></body></html>".encode("cp1254")


def _pdf(text: str) -> bytes:
    objs = []
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
    objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    return out


async def test_html_utf8_keeps_turkish():
    md = await to_markdown(HTML, "text/html")
    assert "ığüşöçİĞÜŞÖÇ" in md and "KARAR" in md


async def test_html_cp1254_fallback_decoding():
    md = await to_markdown(HTML_CP1254, "text/html")
    assert "şğıİ" in md


async def test_pdf_text_extracted():
    md = await to_markdown(_pdf("Temyiz isteminin reddine karar verildi"), "application/pdf")
    assert "Temyiz isteminin reddine" in md


async def test_unsupported_mime():
    with pytest.raises(ConvertError):
        await to_markdown(b"x", "image/png")


async def test_html_without_charset_meta_is_not_mojibake():
    md = await to_markdown(HTML, "text/html")  # HTML sabitinde meta charset YOK
    for bad in ("체", "챌", "캇", "Ã"):
        assert bad not in md
