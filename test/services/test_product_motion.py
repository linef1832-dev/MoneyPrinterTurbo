"""สไตล์รีวิวสินค้า: พื้นหลังเบลอ + รูปเต็มตัว"""

import numpy as np
from moviepy import ImageClip

from app.models.schema import ImageMotion
from app.services import video


def test_product_frame_fills_canvas_and_keeps_whole_image():
    img = np.zeros((400, 400, 3), dtype="uint8")
    img[:, :] = (250, 200, 30)
    clip = ImageClip(img).with_duration(1)
    for variant in range(4):
        frame = video._product_showcase_clip(clip, (108, 192), 1.0, variant).get_frame(0.5)
        assert frame.shape == (192, 108, 3)
        # กลางจอคือรูปสินค้า (ไม่ถูกตัดทิ้ง), ขอบบนคือพื้นหลังที่มืดลง
        assert tuple(frame[96, 54]) == (250, 200, 30)
        assert frame[2, 54].sum() < frame[96, 54].sum()


def test_product_clip_files_are_recognized_as_intermediates():
    name = "a" * 64 + f".{ImageMotion.product.value}-1080x1920-" + "b" * 16 + ".mp4"
    assert video.is_image_render_intermediate(name)
