import json
import subprocess
import sys

import pytest
from PIL import Image

from app.video import ffmpeg
from app.video.base import RenderRequest
from app.video.demo import DemoProvider

P = ffmpeg.VideoParams(width=1080, height=1920, fps=30, photo_seconds=3, transition_sec=0.6)


def filters(cmd):
    return cmd[cmd.index("-filter_complex") + 1]


@pytest.mark.parametrize("n", [1, 3, 5])
def test_slideshow_command_structure(tmp_path, n):
    frames = [tmp_path / f"{i}.png" for i in range(n)]
    cmd = ffmpeg.build_slideshow_command(frames, ffmpeg.MOTIONS, ["fade"], P, tmp_path / "out.mp4")
    f = filters(cmd)
    assert cmd.count("-loop") == n
    assert f.count("zoompan") == n
    assert f.count("xfade") == n - 1
    for i in range(1, n):
        assert f"offset={round(i * (3 - 0.6), 3)}" in f
    assert "scale=2160:3840" in f  # увеличение в 2 раза перед zoompan
    assert "s=1080x1920" in f
    for flag in ("-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", "libx264"):
        assert flag in cmd
    assert any("anullsrc" in a for a in cmd)


def test_single_frame_has_no_xfade(tmp_path):
    cmd = ffmpeg.build_slideshow_command([tmp_path / "a.png"], ["zoom_in"], ["fade"], P, tmp_path / "o.mp4")
    assert "xfade" not in filters(cmd)


@pytest.mark.parametrize("aspect,size", [("9:16", "1080x1920"), ("1:1", "1080x1080"), ("16:9", "1920x1080")])
def test_sizes_per_aspect(tmp_path, aspect, size):
    w, h = RenderRequest([], "simple", aspect, tmp_path).size
    p = ffmpeg.VideoParams(width=w, height=h)
    cmd = ffmpeg.build_slideshow_command([tmp_path / "a.png"], ["zoom_in"], ["fade"], p, tmp_path / "o.mp4")
    assert f"s={size}" in filters(cmd)


def test_before_after_uses_wipeleft(tmp_path):
    from app.video.demo import TEMPLATES

    tpl = TEMPLATES["before_after"]
    cmd = ffmpeg.build_slideshow_command([tmp_path / "a.png", tmp_path / "b.png"], tpl["motions"],
                                         tpl["transitions"], P, tmp_path / "o.mp4")
    assert "transition=wipeleft" in filters(cmd)


def test_overlays_and_concat(tmp_path):
    ov = [ffmpeg.Overlay(tmp_path / "cap.png", 0, 3), ffmpeg.Overlay(tmp_path / "wm.png")]
    cmd = ffmpeg.build_concat_command([tmp_path / "c1.mp4", tmp_path / "c2.mp4"], P, tmp_path / "o.mp4", ov,
                                      end_frame=tmp_path / "end.png")
    f = filters(cmd)
    assert "concat=n=3:v=1:a=0" in f
    assert f.count("overlay=") == 2
    assert "between(t,0,3)" in f


def test_duration_formula():
    assert ffmpeg.slideshow_duration(4, P) == 10.2
    assert ffmpeg.slideshow_duration(1, P) == 3


async def test_run_ffmpeg_timeout_kills_process():
    cmd = [sys.executable, "-c", "import time; time.sleep(30)"]
    with pytest.raises(ffmpeg.FfmpegError, match="не уложился"):
        await ffmpeg.run_ffmpeg(cmd, timeout=0.5)


async def test_run_ffmpeg_reports_stderr_tail():
    cmd = [sys.executable, "-c", "import sys; [print(f'line{i}', file=sys.stderr) for i in range(30)]; sys.exit(3)"]
    with pytest.raises(ffmpeg.FfmpegError) as err:
        await ffmpeg.run_ffmpeg(cmd, timeout=10)
    assert "line29" in str(err.value) and "line5\n" not in str(err.value)


async def test_run_ffmpeg_not_found():
    with pytest.raises(ffmpeg.FfmpegError, match="не найден"):
        await ffmpeg.run_ffmpeg(["definitely-no-such-ffmpeg"], timeout=5)


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.ffmpeg
async def test_demo_render_integration(tmp_path, settings):
    settings.PHOTO_SECONDS, settings.TRANSITION_SEC = 3, 0.6
    photos = []
    for i, size in enumerate([(800, 1200), (1200, 800), (900, 900)]):
        path = tmp_path / f"p{i}.jpg"
        Image.new("RGB", size, (60 * i, 120, 200 - 50 * i)).save(path)
        photos.append(path)
    req = RenderRequest(photos=photos, template="banya_portfolio", aspect="9:16", out_dir=tmp_path / "job",
                        caption="Парилка из липы", watermark="демо", end_card="Пишите в директ")
    # уменьшаем кадр для скорости теста
    from app.video import base
    base.SIZES["9:16"], original = (360, 640), base.SIZES["9:16"]
    try:
        result = await DemoProvider(settings).render(req)
    finally:
        base.SIZES["9:16"] = original
    info = ffprobe(result)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert (video["width"], video["height"]) == (360, 640)
    assert abs(float(info["format"]["duration"]) - (4 * 3 - 3 * 0.6)) <= 0.5
