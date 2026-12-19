import pytest
from PIL import Image

from app.config import DEFAULT_FONT
from app.video import imageprep
from app.video.base import SIZES


def exif_with_gps_and_rotation() -> Image.Exif:
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: повернуть на 90°
    exif[0x010F] = "PhoneMaker"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (55.0, 45.0, 0.0)
    return exif


def test_sanitize_strips_exif_and_rotates(tmp_path):
    src, dst = tmp_path / "in.jpg", tmp_path / "out.jpg"
    Image.new("RGB", (400, 200), "red").save(src, exif=exif_with_gps_and_rotation())
    with Image.open(src) as check:
        assert check.getexif().get_ifd(0x8825)  # GPS действительно был
    w, h = imageprep.sanitize_photo(src, dst)
    assert (w, h) == (200, 400)  # поворот по EXIF применён
    with Image.open(dst) as out:
        assert len(out.getexif()) == 0
        assert "exif" not in out.info


@pytest.mark.parametrize("aspect", ["9:16", "1:1", "16:9"])
@pytest.mark.parametrize("photo_size", [(600, 1000), (1000, 600), (700, 700)])
def test_fit_exact_size(aspect, photo_size):
    frame = imageprep.fit_to_canvas(Image.new("RGB", photo_size, "blue"), SIZES[aspect])
    assert frame.size == SIZES[aspect]


def test_caption_cyrillic_and_labels(tmp_path):
    layer = imageprep.caption_overlay((1080, 1920), "Парилка из липы, полок в 3 яруса", DEFAULT_FONT)
    assert layer.mode == "RGBA" and layer.getbbox() is not None
    base = Image.new("RGB", (1080, 1920), (10, 10, 10))
    labeled = imageprep.draw_label(base, "ДО", DEFAULT_FONT)
    assert labeled.getbbox() != base.getbbox() or labeled.tobytes() != base.tobytes()


def test_before_after_frames_have_labels(tmp_path):
    photos = []
    for i in range(2):
        p = tmp_path / f"{i}.jpg"
        Image.new("RGB", (900, 1600), (30, 30, 30)).save(p)
        photos.append(p)
    plain = imageprep.prepare_frames(photos, (540, 960), tmp_path / "a", DEFAULT_FONT)
    labeled = imageprep.prepare_frames(photos, (540, 960), tmp_path / "b", DEFAULT_FONT, ["ДО", "ПОСЛЕ"], "Конец")
    assert len(labeled) == 3  # 2 фото + концовка
    with Image.open(plain[0]) as a, Image.open(labeled[0]) as b:
        assert a.tobytes() != b.tobytes()


def test_rejects_not_image_and_heic(tmp_path):
    txt = tmp_path / "x.jpg"
    txt.write_text("это не картинка")
    with pytest.raises(imageprep.BadImage):
        imageprep.sanitize_photo(txt, tmp_path / "o.jpg")
    heic = tmp_path / "x.heic"
    heic.write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64)
    with pytest.raises(imageprep.BadImage):
        imageprep.sanitize_photo(heic, tmp_path / "o2.jpg")


def test_rejects_unsupported_format(tmp_path):
    gif = tmp_path / "a.gif"
    Image.new("RGB", (50, 50)).save(gif)
    with pytest.raises(imageprep.BadImage):
        imageprep.sanitize_photo(gif, tmp_path / "o.jpg")


def test_compress_under_limit(tmp_path):
    import os

    p = tmp_path / "big.jpg"
    Image.frombytes("RGB", (2000, 2000), os.urandom(2000 * 2000 * 3)).save(p, quality=100)
    data = imageprep.compress_jpeg(p, 300_000)
    assert len(data) <= 300_000
