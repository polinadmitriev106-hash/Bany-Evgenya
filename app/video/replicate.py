"""Провайдер replicate: настоящее ИИ-видео из фото (платно, включается ключом в .env).

Каждое фото отправляется в image-to-video модель, получаем короткие клипы,
склеиваем их тем же ffmpeg-модулем и накладываем подпись и концовку.
"""

import asyncio
import base64
import time
from pathlib import Path

import httpx
from PIL import Image

from app.config import Settings
from app.video import ffmpeg, imageprep
from app.video.base import RenderRequest
from app.video.demo import build_overlays, video_params

API = "https://api.replicate.com/v1"


class ReplicateError(RuntimeError):
    pass


class ReplicateProvider:
    name = "replicate"

    def __init__(self, settings: Settings, sleep=asyncio.sleep):
        self.settings = settings
        self._sleep = sleep  # в тестах подменяется, чтобы не ждать по-настоящему

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.REPLICATE_API_TOKEN}", "Prefer": "wait=5"}

    def _create_url_and_body(self, data_uri: str) -> tuple[str, dict]:
        model = self.settings.REPLICATE_MODEL
        body: dict = {"input": {self.settings.REPLICATE_INPUT_KEY: data_uri}}
        if ":" in model:  # owner/name:version
            body["version"] = model.split(":", 1)[1]
            return f"{API}/predictions", body
        return f"{API}/models/{model}/predictions", body

    async def make_clip(self, client: httpx.AsyncClient, image_jpeg: bytes, dest: Path) -> str:
        """Один клип из одной картинки. Возвращает id prediction."""
        data_uri = "data:image/jpeg;base64," + base64.b64encode(image_jpeg).decode()
        url, body = self._create_url_and_body(data_uri)
        resp = await client.post(url, json=body, headers=self._headers())
        if resp.status_code >= 400:
            raise ReplicateError(f"Replicate отказал: HTTP {resp.status_code}")
        pred = resp.json()
        pred_id = pred.get("id", "")
        deadline = time.monotonic() + self.settings.AI_TIMEOUT_SEC
        delay = 2.0
        while pred.get("status") not in ("succeeded", "failed", "canceled"):
            if time.monotonic() > deadline:
                raise ReplicateError(f"ИИ-провайдер не ответил за {self.settings.AI_TIMEOUT_SEC} сек")
            await self._sleep(delay)
            delay = min(delay * 1.5, 10.0)  # пауза растёт от 2 до 10 сек
            poll_url = (pred.get("urls") or {}).get("get") or f"{API}/predictions/{pred_id}"
            pred = (await client.get(poll_url, headers=self._headers())).json()
        if pred.get("status") != "succeeded":
            raise ReplicateError(f"ИИ-провайдер вернул статус {pred.get('status')}")
        output = pred.get("output")
        video_url = output[0] if isinstance(output, list) else output
        if not isinstance(video_url, str):
            raise ReplicateError("ИИ-провайдер не вернул ссылку на видео")
        video = await client.get(video_url, follow_redirects=True)
        video.raise_for_status()
        dest.write_bytes(video.content)
        return pred_id

    def _prepare_images(self, req: RenderRequest) -> list[bytes]:
        req.frames_dir.mkdir(parents=True, exist_ok=True)
        result = []
        for i, photo in enumerate(req.photos[: self.settings.AI_MAX_PHOTOS]):
            with Image.open(photo) as img:
                frame = imageprep.fit_to_canvas(img, req.size)
            path = req.frames_dir / f"ai_{i:02d}.jpg"
            frame.save(path, "JPEG", quality=90)
            result.append(imageprep.compress_jpeg(path, 1_000_000))
        return result

    async def render(self, req: RenderRequest) -> Path:
        s = self.settings
        images = await asyncio.to_thread(self._prepare_images, req)
        clips: list[Path] = []
        async with httpx.AsyncClient(timeout=60) as client:
            for i, jpeg in enumerate(images):
                clip = req.frames_dir / f"clip_{i:02d}.mp4"
                req.external_ids.append(await self.make_clip(client, jpeg, clip))
                clips.append(clip)
        end_frame = None
        if req.end_card:
            end_frame = req.frames_dir / "end.png"
            imageprep.end_card(req.size, req.end_card, s.FONT_PATH).save(end_frame)
        overlays = await asyncio.to_thread(build_overlays, req, s)
        cmd = ffmpeg.build_concat_command(clips, video_params(s, req.size), req.result_path, overlays,
                                          end_frame, ffmpeg_path=s.FFMPEG_PATH)
        await ffmpeg.run_ffmpeg(cmd, timeout=s.RENDER_TIMEOUT_SEC)
        return req.result_path
