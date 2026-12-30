"""🛒 สร้างคลิปจากลิงก์ Shopee: ดึงชื่อ/รายละเอียด/รูปสินค้า แล้วเติมให้ฟอร์มสร้างคลิป"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import streamlit as st
from PIL import Image
from loguru import logger

from app.services import llm
from app.services import shopee
from webui.core.settings import _set_runtime_config
from webui.core.widgets import localized_widget_key

STATE_PRODUCT = "shopee_product"
STATE_FILES = "shopee_files"          # list[(name, bytes)]
STATE_MSG = "shopee_message"


class _NamedBytes(io.BytesIO):
    """หน้าตาเหมือนไฟล์ที่อัปโหลด (มี .name) ให้ใช้กับขั้นตอนบันทึกไฟล์เดิมได้"""

    def __init__(self, name: str, data: bytes):
        super().__init__(data)
        self.name = name


def shopee_material_files() -> list:
    """รูปสินค้าจาก Shopee ในรูปแบบเดียวกับไฟล์ที่อัปโหลด (สร้างใหม่ทุกครั้ง อ่านซ้ำได้)"""
    return [_NamedBytes(n, b) for n, b in st.session_state.get(STATE_FILES, [])]


def _download_all(urls, referer):
    files, failed = [], 0
    for i, url in enumerate(urls, 1):
        try:
            data, ext = shopee.download_image(url, referer)
            with Image.open(io.BytesIO(data)) as img:   # ทิ้งไฟล์ที่ไม่ใช่รูปจริง
                img.verify()
            files.append((f"shopee_{i:02d}{ext}", data))
        except Exception as exc:  # noqa: BLE001 — รูปเสียรูปเดียวไม่ควรทำให้ทั้งหมดล้ม
            failed += 1
            logger.info(f"[shopee] image download failed {url}: {exc}")
    return files, failed


def _parse_pasted(raw: str):
    if not raw.startswith("{"):
        return None
    try:
        d = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    imgs = [str(u) for u in (d.get("images") or []) if str(u).startswith("http")]
    return shopee.ShopeeProduct(
        url=str(d.get("url") or ""), title=str(d.get("title") or "").strip(),
        description=str(d.get("description") or "").strip(),
        price=str(d.get("price") or "").strip(), images=imgs[: shopee.MAX_IMAGES],
    )


def _bookmarklet() -> str:
    path = Path(__file__).with_name("bookmarklet.js")
    code = " ".join(line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return "javascript:" + code


def _fetch():
    url = st.session_state.get("shopee_url", "").strip()
    raw = st.session_state.get("shopee_manual_urls", "").strip()
    pasted = _parse_pasted(raw)
    manual = [] if pasted else [
        u.strip() for u in re.split(r"[\s,]+", raw) if u.strip().startswith("http")
    ]
    st.session_state[STATE_MSG] = None
    product = None
    if pasted:
        # ข้อมูลจากบุ๊กมาร์ก (ดึงจากเบราว์เซอร์ของผู้ใช้เอง) ครบกว่า ใช้เลยไม่ต้องดึงซ้ำ
        product = pasted
        url = ""
    if url:
        try:
            product = shopee.fetch_product(url)
        except shopee.ShopeeError as exc:
            st.session_state[STATE_MSG] = ("error", str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("[shopee] fetch failed")
            st.session_state[STATE_MSG] = ("error", f"ดึงข้อมูลไม่สำเร็จ: {exc}")
    if product is None:
        if not manual:
            return
        product = shopee.ShopeeProduct(url=url)
    for u in manual:
        if u not in product.images:
            product.images.append(u)
    files, failed = _download_all(product.images[: shopee.MAX_IMAGES], product.url)
    st.session_state[STATE_PRODUCT] = {
        "title": product.title, "description": product.description,
        "price": product.price, "url": product.url, "images": product.images,
    }
    st.session_state[STATE_FILES] = files
    note = f"ได้รูป {len(files)} รูป" + (f" (โหลดไม่ได้ {failed} รูป)" if failed else "")
    if not files:
        st.session_state[STATE_MSG] = ("warning", "ไม่ได้รูปเลย ให้วางลิงก์รูปเอง หรืออัปโหลดรูปในส่วนตั้งค่าวิดีโอ")
    elif not product.title:
        st.session_state[STATE_MSG] = ("warning", note + " แต่ไม่ได้ชื่อสินค้า ให้พิมพ์หัวข้อคลิปเอง")
    else:
        st.session_state[STATE_MSG] = ("success", note)
    if files or product.title:
        # ดึงเสร็จแล้วกรอกฟอร์มให้เลย ไม่ต้องกดอีกปุ่ม
        level, text = st.session_state[STATE_MSG]
        _apply()
        st.session_state[STATE_MSG] = (level, text + " · ใส่ในฟอร์มแล้ว เลื่อนลงไปกด สร้างวิดีโอ ได้เลย")


def _apply():
    p = st.session_state.get(STATE_PRODUCT) or {}
    if p.get("title"):
        st.session_state["video_subject"] = f"รีวิว {p['title']}"[:300]
        prompt = shopee.build_script_prompt(
            shopee.ShopeeProduct(url=p.get("url", ""), title=p["title"],
                                 description=p.get("description", ""), price=p.get("price", "")),
            max_len=llm.MAX_SCRIPT_PROMPT_LENGTH,
        )
        st.session_state["video_script_prompt"] = prompt
        _set_runtime_config("ui", "video_script_prompt", prompt)
    # ล้างบท/คีย์เวิร์ดเก่า ให้ AI เขียนใหม่จากสินค้านี้
    st.session_state["video_script"] = ""
    st.session_state["video_terms"] = ""
    if st.session_state.get(STATE_FILES):
        st.session_state[localized_widget_key("video_source_select")] = "local"
        _set_runtime_config("app", "video_source", "local")
        # สไตล์คลิปขายของ: รูปเต็มตัวบนพื้นหลังเบลอ ขยับนุ่มๆ + เฟดระหว่างรูป
        st.session_state[localized_widget_key("image_motion_select")] = "product"
        _set_runtime_config("ui", "image_motion", "product")
        st.session_state[localized_widget_key("video_transition_mode_select")] = "FadeIn"
        _set_runtime_config("ui", "video_transition_mode", "FadeIn")
    st.session_state[STATE_MSG] = ("success", "ใส่ข้อมูลสินค้าในฟอร์มแล้ว เลื่อนลงไปกด สร้างวิดีโอ ได้เลย")


def _clear():
    for k in (STATE_PRODUCT, STATE_FILES, STATE_MSG):
        st.session_state.pop(k, None)


def render_shopee_panel():
    with st.expander("🛒 สร้างคลิปจากลิงก์ Shopee", expanded=True):
        st.text_input(
            "ลิงก์สินค้า Shopee",
            key="shopee_url",
            placeholder="https://shopee.co.th/...-i.123456.789012 หรือ https://s.shopee.co.th/xxxx",
        )
        with st.popover("ได้รูปน้อย / ดึงไม่ได้? ใช้ปุ่มบุ๊กมาร์ก"):
            st.markdown(
                "**ตั้งครั้งเดียว:** คัดลอกโค้ดด้านล่าง → คลิกขวาที่แถบบุ๊กมาร์กของ Chrome → "
                "**เพิ่มหน้าเว็บ** → ชื่อ `ดึง Shopee` → ช่อง URL วางโค้ดนี้ → บันทึก\n\n"
                "**ทุกครั้ง:** เปิดหน้าสินค้า Shopee → รอรูปโหลด → กดบุ๊กมาร์ก `ดึง Shopee` → "
                "กลับมาวางในช่องด้านล่าง → กด **ดึงข้อมูลสินค้า**"
            )
            st.code(_bookmarklet(), language=None, wrap_lines=True)
            st.text_area(
                "วางข้อมูลสินค้า (จากบุ๊กมาร์ก) หรือลิงก์รูป บรรทัดละลิงก์",
                key="shopee_manual_urls",
                help="ข้อมูลจากบุ๊กมาร์กขึ้นต้นด้วย { ส่วนลิงก์รูปได้จากคลิกขวาที่รูป → คัดลอกที่อยู่รูปภาพ",
                height=120,
            )
        cols = st.columns(3)
        cols[0].button("ดึงข้อมูล + ใส่ฟอร์ม", on_click=_fetch, type="primary", use_container_width=True)
        has_data = bool(st.session_state.get(STATE_PRODUCT))
        cols[1].button("ใส่ฟอร์มอีกครั้ง", on_click=_apply, disabled=not has_data, use_container_width=True)
        cols[2].button("ล้าง", on_click=_clear, disabled=not has_data, use_container_width=True)

        msg = st.session_state.get(STATE_MSG)
        if msg:
            getattr(st, msg[0])(msg[1])

        p = st.session_state.get(STATE_PRODUCT)
        if p:
            if p.get("title"):
                st.markdown(f"**{p['title']}**" + (f" · ฿{p['price']}" if p.get("price") else ""))
            if p.get("description"):
                st.caption(p["description"][:300] + ("…" if len(p["description"]) > 300 else ""))
            files = st.session_state.get(STATE_FILES, [])
            if files:
                try:
                    st.image([b for _, b in files], width=90)
                except Exception:  # noqa: BLE001 — พรีวิวพังไม่ควรทำให้ทั้งหน้าพัง
                    st.caption(f"ได้รูป {len(files)} รูป")
                st.caption("รูปพวกนี้จะใช้เป็นภาพในคลิป (แหล่งภาพ = ไฟล์ในเครื่อง) อัปโหลดรูป/คลิปเพิ่มเองได้ในส่วนตั้งค่าวิดีโอ")
