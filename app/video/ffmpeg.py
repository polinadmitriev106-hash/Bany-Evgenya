"""Сборка команд ffmpeg и их запуск. Функции build_* только строят список аргументов,
поэтому их легко проверять тестами без самого ffmpeg."""

import asyncio
import shutil
from dataclasses import dataclass
from pathlib import Path

# движения камеры (эффект Кена Бёрнса), чередуются по кадрам
MOTIONS = ["zoom_in", "zoom_out", "pan_left", "pan_right"]
ZOOM = 0.12  # насколько приближаем за один кадр (12%)


class FfmpegError(RuntimeError):
    """ffmpeg не найден, упал или не уложился во время."""


@dataclass
class Overlay:
    """Прозрачная PNG-картинка поверх видео (подпись, водяной знак) с start по end секунду."""

    path: Path
    start: float = 0.0
    end: float | None = None  # None = до конца ролика


@dataclass
class VideoParams:
    width: int
    height: int
    fps: int = 30
    photo_seconds: float = 3.0
    transition_sec: float = 0.6


def slideshow_duration(n_clips: int, p: VideoParams) -> float:
    """Длина ролика: N клипов минус наложения переходов."""
    return round(n_clips * p.photo_seconds - max(n_clips - 1, 0) * p.transition_sec, 3)


def zoompan_filter(motion: str, p: VideoParams) -> str:
    """Фильтр плавного зума/панорамы. d=1: каждый входной кадр даёт один выходной,
    а положение считается по номеру кадра `on`, поэтому движение ровное."""
    last = max(int(round(p.fps * p.photo_seconds)) - 1, 1)
    t = f"on/{last}"  # от 0 до 1 за время клипа
    center_x, center_y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "zoom_in":
        z, x, y = f"1+{ZOOM}*{t}", center_x, center_y
    elif motion == "zoom_out":
        z, x, y = f"{1 + ZOOM}-{ZOOM}*{t}", center_x, center_y
    elif motion == "pan_left":
        z, x, y = f"{1 + ZOOM}", f"(iw-iw/zoom)*(1-{t})", center_y
    else:  # pan_right
        z, x, y = f"{1 + ZOOM}", f"(iw-iw/zoom)*{t}", center_y
    return f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={p.width}x{p.height}:fps={p.fps}"


def _overlay_chain(base: str, first_input: int, overlays: list[Overlay], parts: list[str],
                   shortest: bool = False) -> str:
    """Добавляет наложения PNG поверх видео, возвращает имя итогового потока."""
    for k, ov in enumerate(overlays):
        enable = f":enable='between(t,{ov.start},{ov.end})'" if ov.end is not None else ""
        out = f"o{k}"
        stop = ":shortest=1" if shortest else ""  # закончить вместе с видео
        parts.append(f"[{base}][{first_input + k}:v]overlay=0:0:format=auto{stop}{enable}[{out}]")
        base = out
    return base


def _output_args(ffmpeg_path: str, inputs: list[str], filters: list[str], vout: str,
                 audio_index: int, out: Path, fps: int) -> list[str]:
    return [
        ffmpeg_path, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
        *inputs,
        # Ограничиваем потоки: по умолчанию ffmpeg берёт по потоку на ядро сервера
        # и на машине с лимитом памяти (512 МБ в контейнере) падает по нехватке памяти.
        "-filter_threads", "1", "-filter_complex_threads", "1",
        "-filter_complex", ";".join(filters),
        "-map", f"[{vout}]", "-map", f"{audio_index}:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-threads", "2", "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", "-shortest", str(out),
    ]


def build_slideshow_command(frames: list[Path], motions: list[str], transitions: list[str], p: VideoParams,
                            out: Path, overlays: list[Overlay] | None = None,
                            ffmpeg_path: str = "ffmpeg") -> list[str]:
    """Слайд-шоу: каждый кадр (включая концовку) = клип с зумом, между клипами xfade."""
    overlays = overlays or []
    n = len(frames)
    total = slideshow_duration(n, p)
    inputs: list[str] = []
    parts: list[str] = []
    for i, frame in enumerate(frames):
        inputs += ["-loop", "1", "-framerate", str(p.fps), "-t", str(p.photo_seconds), "-i", str(frame)]
        motion = motions[i % len(motions)]
        # увеличиваем картинку в 2 раза перед zoompan, иначе кадр «дрожит»
        parts.append(f"[{i}:v]scale={p.width * 2}:{p.height * 2},{zoompan_filter(motion, p)},"
                     f"setsar=1,format=yuv420p[v{i}]")
    base = "v0"
    for i in range(1, n):
        # offset: момент начала перехода; концовка считается обычным клипом
        offset = round(i * (p.photo_seconds - p.transition_sec), 3)
        tr = transitions[(i - 1) % len(transitions)]
        parts.append(f"[{base}][v{i}]xfade=transition={tr}:duration={p.transition_sec}:offset={offset}[x{i}]")
        base = f"x{i}"
    for ov in overlays:
        inputs += ["-loop", "1", "-framerate", str(p.fps), "-t", str(total), "-i", str(ov.path)]
    vout = _overlay_chain(base, n, overlays, parts)
    audio_index = n + len(overlays)
    # тихая дорожка: некоторые соцсети не принимают видео без звука
    inputs += ["-f", "lavfi", "-t", str(total), "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
    return _output_args(ffmpeg_path, inputs, parts, vout, audio_index, out, p.fps)


def build_concat_command(clips: list[Path], p: VideoParams, out: Path, overlays: list[Overlay] | None = None,
                         end_frame: Path | None = None, ffmpeg_path: str = "ffmpeg") -> list[str]:
    """Склейка ИИ-клипов (разной длины и размера) в один ролик + подпись и концовка."""
    overlays = overlays or []
    inputs: list[str] = []
    parts: list[str] = []
    for clip in clips:
        inputs += ["-i", str(clip)]
    sources = len(clips)
    if end_frame is not None:
        inputs += ["-loop", "1", "-framerate", str(p.fps), "-t", str(p.photo_seconds), "-i", str(end_frame)]
        sources += 1
    w, h = p.width, p.height
    for i in range(sources):
        parts.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                     f"fps={p.fps},setsar=1,format=yuv420p[c{i}]")
    parts.append("".join(f"[c{i}]" for i in range(sources)) + f"concat=n={sources}:v=1:a=0[cat]")
    for ov in overlays:
        inputs += ["-loop", "1", "-i", str(ov.path)]
    # у зацикленных PNG нет конца, поэтому overlay заканчивается вместе с видео (shortest=1)
    vout = _overlay_chain("cat", sources, overlays, parts, shortest=True)
    inputs += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
    return _output_args(ffmpeg_path, inputs, parts, vout, sources + len(overlays), out, p.fps)


def ffmpeg_available(ffmpeg_path: str = "ffmpeg") -> bool:
    return shutil.which(ffmpeg_path) is not None


async def run_ffmpeg(cmd: list[str], timeout: float) -> None:
    """Запускает ffmpeg (или любую команду) асинхронно, чтобы бот не зависал.
    По таймауту процесс убивается. В ошибку попадают последние 20 строк stderr."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError as exc:
        raise FfmpegError(f"ffmpeg не найден ({cmd[0]}). Установите ffmpeg или задайте FFMPEG_PATH") from exc
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise FfmpegError(f"ffmpeg не уложился в {timeout:g} сек и был остановлен") from None
    if proc.returncode != 0:
        tail = "\n".join(stderr.decode("utf-8", "replace").strip().splitlines()[-20:])
        raise FfmpegError(f"ffmpeg завершился с кодом {proc.returncode}:\n{tail}")
