"""ตัวดึงข้อมูล Shopee — ทดสอบแบบออฟไลน์ด้วย mock"""

from unittest import mock

import pytest

from app.services import shopee


@pytest.mark.parametrize("url,ids", [
    ("https://shopee.co.th/หูฟัง-ไร้สาย-i.123456.987654321?sp_atk=x", ("123456", "987654321")),
    ("https://shopee.co.th/product/111/222", ("111", "222")),
    ("https://shopee.co.th/myshop/333/444?x=1", ("333", "444")),
])
def test_parse_ids(url, ids):
    assert shopee.parse_ids(url) == ids


def test_parse_ids_rejects_non_product():
    with pytest.raises(shopee.ShopeeError):
        shopee.parse_ids("https://shopee.co.th/")


def test_resolve_rejects_other_sites():
    with pytest.raises(shopee.ShopeeError):
        shopee.resolve_url("https://lazada.co.th/products/x")


class _Resp:
    def __init__(self, text="", js=None, url=""):
        self.text, self._js, self.url = text, js, url

    def json(self):
        if self._js is None:
            raise ValueError("no json")
        return self._js


def test_fetch_from_api():
    api = {"data": {"item": {"name": "หูฟัง X", "description": "เบสแน่น",
                             "price": 19900000, "images": ["abc123def456ghi789jkl0"]}}}
    with mock.patch.object(shopee.requests, "get", return_value=_Resp(js=api)):
        p = shopee.fetch_product("https://shopee.co.th/x-i.1.2")
    assert p.title == "หูฟัง X"
    assert p.price == "199"
    assert p.images == ["https://down-th.img.susercontent.com/file/abc123def456ghi789jkl0"]


def test_fetch_falls_back_to_html():
    page = (
        '<meta property="og:title" content="ลำโพง Y | Shopee Thailand">'
        '<meta property="og:image" content="https://down-th.img.susercontent.com/file/th-11134207-aaaaaaaaaaaaaaaaaaaa">'
        '<script>{"img":"https:\\/\\/down-th.img.susercontent.com\\/file\\/th-11134207-bbbbbbbbbbbbbbbbbbbb_tn"}</script>'
    )
    blocked = {"error": 90309999, "data": None}

    def fake_get(url, **kw):
        return _Resp(js=blocked) if "/api/" in url else _Resp(text=page)

    with mock.patch.object(shopee.requests, "get", side_effect=fake_get):
        p = shopee.fetch_product("https://shopee.co.th/y-i.5.6")
    assert p.title == "ลำโพง Y"
    assert len(p.images) == 2 and all("_tn" not in u for u in p.images)


def test_fetch_nothing_raises():
    with mock.patch.object(shopee.requests, "get", return_value=_Resp(js={"error": 1})):
        with pytest.raises(shopee.ShopeeError):
            shopee.fetch_product("https://shopee.co.th/y-i.5.6")


def test_prompt_is_capped_and_grounded():
    p = shopee.ShopeeProduct(url="", title="T", description="ก" * 5000, price="99")
    out = shopee.build_script_prompt(p, max_len=2000)
    assert len(out) <= 2000 and "ราคา: 99 บาท" in out and "ห้ามแต่ง" in out


def test_image_ids_from_shared_link_used_when_blocked():
    url = ("https://shopee.co.th/G3066-%E0%B8%81%E0%B8%B2%E0%B8%87-i.655608979.55069887849"
           "?extraParams=%7B%7D&image_ids=th-11134207-81ztp-murdjip9pwxv28")
    with mock.patch.object(shopee.requests, "get", return_value=_Resp(js={"error": 90309999})):
        p = shopee.fetch_product(url)
    assert (p.shop_id, p.item_id) == ("655608979", "55069887849")
    assert p.images == ["https://down-th.img.susercontent.com/file/th-11134207-81ztp-murdjip9pwxv28"]
