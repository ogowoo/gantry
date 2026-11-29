# -*- coding: utf-8 -*-
"""ai_edit.py — 云端生成式图像编辑 Provider（任务书 §4.4 / Phase 4）。

- OpenAI 兼容 `/images/edits`（gpt-image-1 等）：image + mask + prompt 局部重绘；
  mask 语义转换：本地 mask 255=选中 → OpenAI mask 透明=待编辑。
- 凭据复用 image-gen 插件同款（config api_key / OPENAI_API_KEY 环境变量）。
- 失败重试：网络错误/5xx 重试 ≤1 次；4xx（参数/鉴权）不重试。
- dashscope 局部重绘（异步任务）留 Provider 位：未实装时返回可行动错误。
- 测试通过 edit_fn 注入 mock，CI 零网络零真实 Key。
"""
from __future__ import annotations

import base64
import io
from typing import Any, Awaitable, Callable

import numpy as np


class AiEditError(RuntimeError):
    """可预期的云端编辑失败；消息可直接反馈给用户。"""


def providers() -> list[dict[str, Any]]:
    key = _env_key("OPENAI_API_KEY")
    out = []
    out.append({"name": "openai", "available": bool(key),
                "model": "gpt-image-1", "deterministic": False,
                "note": "OpenAI 兼容 /images/edits（gpt-image-1 局部重绘）"
                        + ("" if key else "；未配置 OPENAI_API_KEY")})
    out.append({"name": "dashscope", "available": False, "deterministic": False,
                "note": "通义万相局部重绘（异步任务）暂未实装；请用 openai 兼容端点"})
    return out


def _env_key(name: str) -> str:
    import os
    return str(os.environ.get(name) or "").strip()


def mask_to_openai_png(mask: np.ndarray) -> bytes:
    """本地 mask（255=选中）→ OpenAI edits mask（选中区域 alpha=0 待编辑）。"""
    import cv2
    m = np.asarray(mask)
    if m.ndim != 2:
        raise AiEditError("mask 必须是单通道")
    h, w = m.shape
    rgba = np.zeros((h, w, 4), np.uint8)
    rgba[:, :, :3] = 255
    rgba[:, :, 3] = np.where(m > 127, 0, 255)      # 选中 → 透明（待编辑）
    ok, buf = cv2.imencode(".png", rgba)
    if not ok:
        raise AiEditError("mask 编码失败")
    return buf.tobytes()


async def _openai_edit(image_png: bytes, mask_png: bytes, prompt: str, *,
                       model: str, base_url: str, api_key: str,
                       reference_png: bytes | None = None) -> bytes:
    import httpx
    files: list[tuple[str, tuple[str, bytes, str]]] = [
        ("image[]", ("image.png", image_png, "image/png")),
        ("mask", ("mask.png", mask_png, "image/png")),
    ]
    if reference_png:
        files.append(("image[]", ("reference.png", reference_png, "image/png")))
    data = {"model": model, "prompt": prompt, "n": "1"}
    headers = {"Authorization": "Bearer " + api_key}
    async with httpx.AsyncClient(timeout=180, follow_redirects=True) as client:
        resp = await client.post(base_url.rstrip("/") + "/images/edits",
                                 headers=headers, data=data, files=files)
    if resp.status_code >= 400:
        raise AiEditError(
            f"云端编辑 HTTP {resp.status_code}: {resp.text[:300]}"
            + ("（4xx 不重试：请检查模型/参数/Key）" if resp.status_code < 500 else ""))
    items = (resp.json().get("data") or [])
    if not items:
        raise AiEditError("云端编辑返回空结果")
    item = items[0]
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"])
    if item.get("url"):
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
            r = await client.get(item["url"])
            r.raise_for_status()
            return r.content
    raise AiEditError("云端编辑结果既没有 b64_json 也没有 url")


async def ai_edit(image_png: bytes, mask: np.ndarray, prompt: str, *,
                  provider: str = "openai", model: str = "",
                  base_url: str = "", api_key: str = "",
                  reference_b64: str = "",
                  edit_fn: Callable[..., Awaitable[bytes]] | None = None,
                  retries: int = 1) -> dict:
    """云端局部重绘 → {ok, image_png, provider, model, attempts}；失败抛 AiEditError。

    edit_fn(image_png, mask_png, prompt, **kw) 可注入（测试 mock，CI 零网络）。
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        raise AiEditError("编辑指令不能为空")
    if not image_png:
        raise AiEditError("源图为空")
    provider = str(provider or "openai").strip().lower()
    if provider == "dashscope":
        info = next(p for p in providers() if p["name"] == "dashscope")
        raise AiEditError(info["note"])
    if provider != "openai":
        raise AiEditError(f"未知云端编辑 Provider {provider!r}")
    mask_png = mask_to_openai_png(mask)
    ref_png = base64.b64decode(reference_b64) if reference_b64 else None
    if edit_fn is None:
        key = api_key or _env_key("OPENAI_API_KEY")
        if not key:
            raise AiEditError("未配置 OPENAI_API_KEY（或插件 config ai_edit_api_key）")
        base_url = base_url or "https://api.openai.com/v1"
        model = model or "gpt-image-1"

        async def edit_fn(img, msk, prm, **kw):  # noqa: ANN001
            return await _openai_edit(img, msk, prm, model=kw.get("model") or model,
                                      base_url=base_url, api_key=key,
                                      reference_png=kw.get("reference_png"))
    last_err: Exception | None = None
    for attempt in range(1, max(1, int(retries) + 1) + 1):
        try:
            out = await edit_fn(image_png, mask_png, prompt,
                                model=model, reference_png=ref_png)
            if not out:
                raise AiEditError("云端编辑返回空图片")
            return {"ok": True, "image_png": out, "provider": provider,
                    "model": model or "gpt-image-1", "attempts": attempt}
        except AiEditError as exc:
            last_err = exc
            if "HTTP 4" in str(exc):
                break                          # 4xx 不重试
        except Exception as exc:               # 网络/超时等：可重试
            last_err = exc
    raise AiEditError(f"云端编辑失败（{attempt} 次尝试）："
                      f"{type(last_err).__name__}: {str(last_err)[:300]}")
