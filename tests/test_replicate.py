import base64
import json
import logging

import httpx
import pytest
import respx
from PIL import Image

from app.video.registry import get_video_provider
from app.video.replicate import ReplicateError, ReplicateProvider

TOKEN = "r8_SECRET_TOKEN_123456"


async def no_sleep(_):
    return None


def provider(settings, **kw):
    settings.REPLICATE_API_TOKEN = TOKEN
    settings.REPLICATE_MODEL = kw.get("model", "owner/img2vid")
    settings.REPLICATE_INPUT_KEY = "start_image"
    settings.AI_TIMEOUT_SEC = kw.get("timeout", 600)
    return ReplicateProvider(settings, sleep=no_sleep)


def test_registry_fallback_to_demo_without_token(settings, caplog):
    settings.VIDEO_PROVIDER = "replicate"
    with caplog.at_level(logging.WARNING):
        p = get_video_provider(settings)
    assert p.name == "demo"
    assert "demo" in caplog.text


@respx.mock
async def test_prediction_flow(settings, tmp_path, caplog):
    p = provider(settings)
    create = respx.post("https://api.replicate.com/v1/models/owner/img2vid/predictions").mock(
        return_value=httpx.Response(201, json={"id": "abc", "status": "starting",
                                               "urls": {"get": "https://api.replicate.com/v1/predictions/abc"}}))
    respx.get("https://api.replicate.com/v1/predictions/abc").mock(side_effect=[
        httpx.Response(200, json={"id": "abc", "status": "processing"}),
        httpx.Response(200, json={"id": "abc", "status": "processing"}),
        httpx.Response(200, json={"id": "abc", "status": "succeeded", "output": "https://cdn.example/v.mp4"}),
    ])
    respx.get("https://cdn.example/v.mp4").mock(return_value=httpx.Response(200, content=b"MP4DATA"))
    dest = tmp_path / "clip.mp4"
    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient() as client:
            pred_id = await p.make_clip(client, b"\xff\xd8jpeg", dest)
    assert pred_id == "abc" and dest.read_bytes() == b"MP4DATA"
    req = create.calls[0].request
    assert req.headers["Authorization"] == f"Bearer {TOKEN}"
    body = json.loads(req.content)
    assert body["input"]["start_image"] == "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8jpeg").decode()
    assert TOKEN not in caplog.text


@respx.mock
async def test_version_model_uses_predictions_endpoint(settings, tmp_path):
    p = provider(settings, model="owner/img2vid:v123")
    route = respx.post("https://api.replicate.com/v1/predictions").mock(
        return_value=httpx.Response(201, json={"id": "x", "status": "failed"}))
    async with httpx.AsyncClient() as client:
        with pytest.raises(ReplicateError, match="failed"):
            await p.make_clip(client, b"img", tmp_path / "c.mp4")
    assert json.loads(route.calls[0].request.content)["version"] == "v123"


@respx.mock
async def test_timeout(settings, tmp_path):
    p = provider(settings, timeout=0)
    respx.post("https://api.replicate.com/v1/models/owner/img2vid/predictions").mock(
        return_value=httpx.Response(201, json={"id": "t", "status": "starting"}))
    respx.get("https://api.replicate.com/v1/predictions/t").mock(
        return_value=httpx.Response(200, json={"id": "t", "status": "processing"}))
    async with httpx.AsyncClient() as client:
        with pytest.raises(ReplicateError, match="не ответил"):
            await p.make_clip(client, b"img", tmp_path / "c.mp4")


def test_limits_photos_to_ai_max(settings, tmp_path):
    from app.video.base import RenderRequest

    p = provider(settings)
    photos = []
    for i in range(6):
        path = tmp_path / f"{i}.jpg"
        Image.new("RGB", (300, 500)).save(path)
        photos.append(path)
    images = p._prepare_images(RenderRequest(photos, "simple", "9:16", tmp_path / "job"))
    assert len(images) == settings.AI_MAX_PHOTOS == 4
    assert all(len(i) <= 1_000_000 for i in images)
