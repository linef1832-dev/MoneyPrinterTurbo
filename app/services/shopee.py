"""ดึงชื่อ รายละเอียด ราคา และรูปสินค้าจากลิงก์ Shopee เพื่อทำคลิปรีวิว

Shopee ไม่มี API สาธารณะ จึงลองหลายทางตามลำดับ แล้วรวมผลที่ได้:
1. API หน้าสินค้า (api/v4) — ได้ข้อมูลครบที่สุด แต่บางครั้งโดนกันบอท
2. หน้า HTML แบบที่ส่งให้บอทพรีวิวลิงก์ (og:title / og:image / JSON-LD)
ถ้าดึงไม่ได้เลย ผู้ใช้ยังวางลิงก์รูปเองหรืออัปโหลดรูปเองได้
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests
from loguru import logger

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
PREVIEW_UAS = (
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Line/13.0.0",
)
TIMEOUT = 15
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMAGES = 12

_ID_PATTERNS = (
    re.compile(r"-i\.(\d+)\.(\d+)"),               # /ชื่อสินค้า-i.SHOP.ITEM
    re.compile(r"/product/(\d+)/(\d+)"),           # /product/SHOP/ITEM
    re.compile(r"/[^/]+/(\d+)/(\d+)(?:[/?#]|$)"),  # /ชื่อร้าน/SHOP/ITEM
)
_IMG_URL_RE = re.compile(
    r"https?:(?:\\?/){2}(?:down-[a-z]+\.img\.susercontent\.com|cf\.shopee\.[a-z.]+|"
    r"[a-z0-9-]+\.susercontent\.com)(?:\\?/)file(?:\\?/)([A-Za-z0-9_-]{20,})"
)


class ShopeeError(Exception):
    pass


@dataclass
class ShopeeProduct:
    url: str
    shop_id: str = ""
    item_id: str = ""
    title: str = ""
    description: str = ""
    price: str = ""
    images: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def _host(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host if "shopee" in host else "shopee.co.th"


def _img_host(host: str) -> str:
    tld = host.split("shopee.", 1)[-1]
    region = {"co.th": "th", "com.my": "my", "sg": "sg", "ph": "ph", "vn": "vn",
              "co.id": "id", "tw": "tw", "com.br": "br"}.get(tld, "th")
    return f"https://down-{region}.img.susercontent.com/file/"


def resolve_url(url: str) -> str:
    """ขยายลิงก์สั้น (s.shopee.co.th / shp.ee) ให้เป็นลิงก์หน้าสินค้า"""
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    host = urlparse(url).netloc.lower()
    if "shopee" not in host and "shp.ee" not in host:
        raise ShopeeError("ลิงก์นี้ไม่ใช่ลิงก์ Shopee")
    if any(p.search(urlparse(url).path) for p in _ID_PATTERNS):
        return url
    try:
        r = requests.get(url, headers={"User-Agent": BROWSER_UA}, timeout=TIMEOUT,
                         allow_redirects=True)
        final = r.url
        if any(p.search(urlparse(final).path) for p in _ID_PATTERNS):
            return final
        m = re.search(r"https?://shopee\.[a-z.]+/[^\"'\s<>]*?-i\.\d+\.\d+", r.text)
        if m:
            return m.group(0)
        return final
    except requests.RequestException as exc:
        raise ShopeeError(f"เปิดลิงก์ไม่ได้: {exc}") from exc


def parse_ids(url: str) -> tuple[str, str]:
    path = urlparse(url).path
    for p in _ID_PATTERNS:
        m = p.search(path)
        if m:
            return m.group(1), m.group(2)
    raise ShopeeError("หาเลขสินค้าในลิงก์ไม่เจอ (ต้องเป็นลิงก์หน้าสินค้า)")


def _fmt_price(raw) -> str:
    try:
        v = int(raw) / 100000
        return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"
    except (TypeError, ValueError):
        return ""


def _add_images(product: ShopeeProduct, values, base: str) -> None:
    for v in values or []:
        if not v:
            continue
        v = str(v).replace("\\/", "/")
        if v.startswith("http"):
            m = _IMG_URL_RE.search(v)
            v = m.group(1) if m else v
        v = re.sub(r"_tn$", "", v)
        full = v if v.startswith("http") else base + v
        if full not in product.images:
            product.images.append(full)


def _try_api(product: ShopeeProduct, host: str) -> None:
    base = _img_host(host)
    headers = {
        "User-Agent": BROWSER_UA,
        "Referer": product.url,
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "X-API-SOURCE": "pc",
        "X-Shopee-Language": "th",
    }
    endpoints = (
        f"https://{host}/api/v4/pdp/get_pc?item_id={product.item_id}&shop_id={product.shop_id}",
        f"https://{host}/api/v4/item/get?itemid={product.item_id}&shopid={product.shop_id}",
    )
    for ep in endpoints:
        try:
            r = requests.get(ep, headers=headers, timeout=TIMEOUT)
            data = r.json()
        except (requests.RequestException, ValueError) as exc:
            logger.info(f"[shopee] api failed {ep}: {exc}")
            continue
        d = data.get("data") or {}
        item = d.get("item") if isinstance(d.get("item"), dict) else d
        if not isinstance(item, dict) or not (item.get("name") or item.get("title")):
            logger.info(f"[shopee] api no item {ep}: error={data.get('error')}")
            continue
        product.title = product.title or item.get("name") or item.get("title") or ""
        product.description = product.description or item.get("description") or ""
        price = item.get("price") or item.get("price_min")
        if not price and isinstance(d.get("product_price"), dict):
            price = (d["product_price"].get("price") or {}).get("single_value")
        product.price = product.price or _fmt_price(price)
        _add_images(product, item.get("images"), base)
        for model in item.get("tier_variations") or []:
            _add_images(product, model.get("images"), base)
        product.sources.append("api")
        return


def _meta(text: str, prop: str) -> str:
    m = re.search(
        rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']*)',
        text, re.I,
    ) or re.search(
        rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(prop)}["\']',
        text, re.I,
    )
    return html.unescape(m.group(1)).strip() if m else ""


def _try_html(product: ShopeeProduct, host: str) -> None:
    base = _img_host(host)
    for ua in PREVIEW_UAS:
        try:
            r = requests.get(product.url, headers={"User-Agent": ua,
                             "Accept-Language": "th,en;q=0.8"}, timeout=TIMEOUT)
        except requests.RequestException as exc:
            logger.info(f"[shopee] html failed ua={ua[:20]}: {exc}")
            continue
        text = r.text or ""
        title = _meta(text, "og:title") or _meta(text, "twitter:title")
        desc = _meta(text, "og:description") or _meta(text, "description")
        img = _meta(text, "og:image")
        for block in re.findall(
            r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', text, re.S | re.I
        ):
            try:
                ld = json.loads(block)
            except ValueError:
                continue
            for obj in ld if isinstance(ld, list) else [ld]:
                if not isinstance(obj, dict) or obj.get("@type") != "Product":
                    continue
                title = title or obj.get("name", "")
                desc = desc or obj.get("description", "")
                imgs = obj.get("image")
                _add_images(product, imgs if isinstance(imgs, list) else [imgs], base)
                offers = obj.get("offers") or {}
                if isinstance(offers, dict) and not product.price:
                    product.price = str(offers.get("price") or offers.get("lowPrice") or "")
        if img:
            _add_images(product, [img], base)
        _add_images(product, _IMG_URL_RE.findall(text), base)
        if title and not product.title:
            product.title = re.sub(r"\s*\|\s*Shopee.*$", "", title)
        if desc and not product.description:
            product.description = desc
        if product.title and product.images:
            product.sources.append("html")
            return


def fetch_product(url: str) -> ShopeeProduct:
    full = resolve_url(url)
    shop_id, item_id = parse_ids(full)
    product = ShopeeProduct(url=full, shop_id=shop_id, item_id=item_id)
    host = _host(full)
    # ลิงก์ที่แชร์จากแอปมักมี image_ids= (รูปที่กำลังดู) ติดมาด้วย ใช้เป็นรูปแรกได้เลย
    from urllib.parse import parse_qs
    for ids in parse_qs(urlparse(full).query).get("image_ids", []):
        _add_images(product, ids.split(","), _img_host(host))
    _try_api(product, host)
    if not product.title or len(product.images) < 2:
        _try_html(product, host)
    product.images = product.images[:MAX_IMAGES]
    product.description = product.description.strip()
    logger.info(
        f"[shopee] item={shop_id}.{item_id} title={bool(product.title)} "
        f"images={len(product.images)} sources={product.sources}"
    )
    if not product.title and not product.images:
        raise ShopeeError(
            "Shopee ไม่ยอมให้ดึงข้อมูลสินค้านี้ (อาจโดนกันบอท) "
            "ให้วางลิงก์รูปเอง หรืออัปโหลดรูปสินค้าแทน"
        )
    return product


_EXT_BY_TYPE = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
                "image/webp": ".webp", "image/bmp": ".bmp"}


def download_image(url: str, referer: str = "") -> tuple[bytes, str]:
    """คืน (ข้อมูลรูป, นามสกุล) ไม่เกิน MAX_IMAGE_BYTES"""
    headers = {"User-Agent": BROWSER_UA}
    if referer:
        headers["Referer"] = referer
    with requests.get(url, headers=headers, timeout=TIMEOUT, stream=True) as r:
        r.raise_for_status()
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        ext = _EXT_BY_TYPE.get(ctype)
        if not ext:
            path_ext = "." + urlparse(url).path.rsplit(".", 1)[-1].lower()
            ext = path_ext if path_ext in _EXT_BY_TYPE.values() or path_ext == ".jpeg" else ""
        if not ext:
            raise ShopeeError(f"ไม่ใช่ไฟล์รูป ({ctype or 'ไม่ทราบชนิด'})")
        data = bytearray()
        for chunk in r.iter_content(64 * 1024):
            data += chunk
            if len(data) > MAX_IMAGE_BYTES:
                raise ShopeeError("รูปใหญ่เกิน 15 MB")
    return bytes(data), ext


def build_script_prompt(product: ShopeeProduct, max_len: int = 2000) -> str:
    """คำสั่งเพิ่มเติมให้ AI เขียนบทขายของจากข้อมูลจริงของสินค้า"""
    head = (
        "เขียนบทคลิปสั้นรีวิว/ขายสินค้านี้เป็นภาษาไทยแบบพูดเป็นกันเอง เปิดด้วยประโยคดึงความสนใจ "
        "บอกจุดเด่นที่มีอยู่จริงในข้อมูลด้านล่างเท่านั้น ห้ามแต่งสเปกหรือโปรโมชันเพิ่มเอง "
        "ปิดท้ายชวนให้กดตะกร้า/ลิงก์ใต้คลิป"
    )
    info = f"\nชื่อสินค้า: {product.title}"
    if product.price:
        info += f"\nราคา: {product.price} บาท"
    room = max_len - len(head) - len(info) - 20
    desc = re.sub(r"\s+", " ", product.description)[: max(room, 0)]
    if desc:
        info += f"\nรายละเอียด: {desc}"
    return (head + info)[:max_len]
