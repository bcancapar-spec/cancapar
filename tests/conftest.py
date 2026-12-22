import base64
import json
import re

import httpx
import pytest

from hukuk_mcp.config import Settings
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.store import Store


def _dec(doc_id, item, birim, ey, es, ky, ks, date_iso, date_str, esas=None, karar=None):
    return {
        "documentId": doc_id, "itemType": {"name": item, "description": item}, "birimId": "1", "birimAdi": birim,
        "esasNoYil": ey, "esasNoSira": es, "kararNoYil": ky, "kararNoSira": ks, "kararTuru": "KARAR",
        "kararTarihi": date_iso, "kararTarihiStr": date_str, "kesinlesmeDurumu": "Kesinleşti",
        "esasNo": esas, "kararNo": karar,
    }


DECISIONS = [
    _dec("100001", "YARGITAYKARARI", "11. Hukuk Dairesi", 2021, 35162, 2021, 9017, "2021-10-05T00:00:00.000+00:00", "05.10.2021", "2021/35162", "2021/9017"),
    _dec("100002", "YARGITAYKARARI", "11. Hukuk Dairesi", 2019, 100, 2020, 50, "2020-02-10T00:00:00.000+00:00", "10.02.2020", None, None),
    _dec("100003", "YARGITAYKARARI", "Hukuk Genel Kurulu", 2007, 0, 2007, 987, "2007-12-12T00:00:00.000+00:00", "12.12.2007", "2007/5-859", "2007/987"),
    _dec("100004", "DANISTAYKARAR", "8. Daire", 2022, 3157, 2023, 4001, "2023-03-01T00:00:00.000+00:00", "01.03.2023", "2022/3157", "2023/4001"),
]

DOC_100001 = (
    "<html><head><meta charset='utf-8'></head><body>"
    "<h1>T.C. YARGITAY 11. HUKUK DAİRESİ</h1>"
    "<p>Dava, ticari defterlerin delil niteliği ve şirket ortaklığından çıkarma istemine ilişkindir.</p>"
    "<p>Mahkemece “Taşınmazın  devrinin   gerçek bir satış olmadığı” gerekçesiyle davanın kabulüne karar verilmiştir.</p>"
    "<p>İNCELEME: Haklı sebeple ortaklıktan çıkarma, ancak son çare olarak başvurulabilecek bir yoldur.</p>"
    "<p>05.10.2021 tarihinde oybirliğiyle karar verildi.</p>"
    "</body></html>"
).encode("utf-8")
DOC_100003 = ("<html><body><b>Hukuk Genel Kurulu 2007/5-859 E. , 2007/987 K.</b>"
              "<p>Direnme kararının bozulmasına, 12.12.2007 gününde oybirliğiyle karar verildi.</p></body></html>").encode("utf-8")


class FakeBedesten:
    """bedesten.adalet.gov.tr'nin test ikizi. Upstream gibi tarih filtresini YOK SAYAR."""

    def __init__(self):
        self.search_calls = 0
        self.doc_calls = 0
        self.script: list = []  # siradaki cagrilar icin: 503 | 429 | "none" (FMTY=ERROR) | "bos" | "badjson"
        self.last_search_payload = None
        self.belgeler: dict[str, bytes] = {}  # testin verdigi metin; yoksa asagidaki sabit metinler

    def _next(self):
        return self.script.pop(0) if self.script else None

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if request.url.path.startswith("/mevzuat/"):
            d = body.get("data") or {}
            if request.url.path.endswith("/searchDocuments") and "mevzuatTurList" in d:
                return httpx.Response(200, json={"data": {"mevzuatList": [{"mevzuatId": 100, "mevzuatNo": "6098", "mevzuatAdi": "TBK"}], "total": 1}})
            if request.url.path.endswith("/getDocumentContent") and d.get("documentType") == "MEVZUAT":
                import base64 as _b64
                return httpx.Response(200, json={"data": {"mimeType": "text/html", "content": _b64.b64encode("<p>MADDE 1- (1) Deneme</p>".encode()).decode()}})
            return httpx.Response(404, text="yok")
        if request.url.path.endswith("/searchDocuments"):
            self.search_calls += 1
            self.last_search_payload = body
            sc = self._next()
            if sc == 429:
                return httpx.Response(429, headers={"Retry-After": "30"}, text="slow down")
            if isinstance(sc, int):
                return httpx.Response(sc, text="err")
            if sc == "none":
                return httpx.Response(200, json={"data": None, "metadata": {"FMTY": "ERROR"}})
            if sc == "bos":
                return httpx.Response(200, json={"data": None})
            if sc == "badjson":
                return httpx.Response(200, text="<html>not json</html>")
            data = body["data"]
            res = [d for d in DECISIONS if d["itemType"]["name"] in data["itemTypeList"]]
            if data.get("birimAdi"):
                res = [d for d in res if d["birimAdi"] == data["birimAdi"]]
            for alan in ("esasNoYil", "esasNoSira", "kararNoYil", "kararNoSira"):  # sunucu tarafi numara filtresi (probe-ek)
                if alan in data:
                    res = [d for d in res if str(d[alan]) == str(data[alan])]
            ph = data["phrase"].strip('"')
            if re.fullmatch(r"\d{4}/[\d-]+", ph):  # numara aramasi: esas/karar alanlarinda eslestir
                res = [d for d in res if ph in (d["esasNo"] or f"{d['esasNoYil']}/{d['esasNoSira']}") or ph in (d["kararNo"] or f"{d['kararNoYil']}/{d['kararNoSira']}")]
            res = sorted(res, key=lambda d: d["kararTarihi"], reverse=True)
            n = data["pageNumber"]
            page = res[(n - 1) * 10: n * 10]
            return httpx.Response(200, json={"data": {"emsalKararList": page, "total": len(res), "start": (n - 1) * 10}, "metadata": {"FMTY": "OK"}})
        if request.url.path.endswith("/getDocumentContent"):
            self.doc_calls += 1
            sc = self._next()
            if isinstance(sc, int):
                return httpx.Response(sc, text="err")
            did = body["data"]["documentId"]
            if did in self.belgeler:
                content = self.belgeler[did]
            elif did == "100001":
                content = DOC_100001
            elif did == "100002":
                content = "<html><body><p>Kısa karar metni. Yargıtay denetimi sonucunda temyiz isteminin reddine, 10.02.2020 tarihinde oybirliğiyle karar verildi.</p></body></html>".encode()
            else:
                return httpx.Response(404, text="yok")
            return httpx.Response(200, json={"data": {"content": base64.b64encode(content).decode(), "mimeType": "text/html", "version": 1}, "metadata": {}})
        return httpx.Response(404)


async def _nosleep(_):
    return None


@pytest.fixture
def fake():
    return FakeBedesten()


@pytest.fixture
def settings(tmp_path):
    return Settings(home=tmp_path, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2, page_chars=200)


@pytest.fixture
def client(settings, fake):
    return BedestenClient(settings, transport=httpx.MockTransport(fake.handler), sleep=_nosleep)


@pytest.fixture
def store(settings):
    s = Store(settings.db_path)
    yield s
    s.close()


@pytest.fixture
def server(settings, store, client):
    return create_server(settings, store=store, client=client)
