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
    dkey = _env_key("DASHSCOPE_API_KEY")
    out = []
    out.append({"name": "openai", "available": bool(key),
                "model": "gpt-image-1", "deterministic": False,
                "note": "OpenAI 兼容 /images/edits（gpt-image-1 局部重绘）"
                        + ("" if key else "；未配置 OPENAI_API_KEY")})
    out.append({"name": "dashscope", "available": bool(dkey),
                "model": "wanx2.1-imageedit", "deterministic": False,
                "note": "通义万相局部重绘（异步任务 description_edit_with_mask；边长需 512~4096，已实测连通）"
                        + ("" if dkey else "；未配置 DASHSCOPE_API_KEY")})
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


_DS_CREATE = "https://dashscope.aliyuncs.com/api/v1/services/aigc/image2image/image-synthesis"
_DS_TASK = "https://dashscope.aliyuncs.com/api/v1/tasks/{}"


async def _dashscope_edit(image_png: bytes, mask_png: bytes, prompt: str, *,
                          model: str, api_key: str,
                          timeout: float = 180.0) -> bytes:
    """通义万相局部重绘（异步任务：创建 → 轮询 → 下载）。

    图片以 base64 data URI 传递（DashScope 支持）；mask 语义：白色=待重绘区域
    （与万相 inpainting 约定一致），本地 255=选中的 mask 需反相——注意这与
    OpenAI（透明=待编辑）不同，转换在本函数内完成。
    """
    import asyncio
    import time

    import cv2
    import httpx
    # 万相 imageedit 的硬约束（真实 API 报错确认）：边长 512~4096。
    # 提前本地预检给可行动错误，比云端任务 FAILED 再回报省一次往返。
    src = cv2.imdecode(np.frombuffer(image_png, np.uint8), cv2.IMREAD_UNCHANGED)
    if src is None:
        raise AiEditError("源图解码失败")
    sh, sw = src.shape[:2]
    if not (512 <= sh <= 4096 and 512 <= sw <= 4096):
        raise AiEditError(
            f"DashScope 局部重绘要求图片宽高均在 512~4096 像素（当前 {sw}x{sh}）；"
            "请先用 resize 放大到 512 以上")
    m = cv2.imdecode(np.frombuffer(mask_png, np.uint8), cv2.IMREAD_UNCHANGED)
    if m is None:
        raise AiEditError("mask 解码失败")
    if m.ndim == 3:
        # OpenAI 语义的 RGBA（透明=待编辑）→ 万相语义（白=待编辑）
        m = np.where(m[:, :, 3] < 128, 255, 0).astype(np.uint8)
    ok, ds_mask = cv2.imencode(".png", m)
    if not ok:
        raise AiEditError("mask 重编码失败")
    b64_img = "data:image/png;base64," + base64.b64encode(image_png).decode()
    b64_mask = "data:image/png;base64," + base64.b64encode(ds_mask.tobytes()).decode()
    headers = {"Authorization": "Bearer " + api_key,
               "Content-Type": "application/json", "X-DashScope-Async": "enable"}
    # 万相 wanx2.1-imageedit 的带 mask 局部重绘 function 是
    # description_edit_with_mask（真实 API 报错确认：inpainting 不是合法值，
    # 合法值含 description_edit_with_mask / expand 等）。
    body = {"model": model,
            "input": {"function": "description_edit_with_mask", "prompt": prompt,
                      "base_image_url": b64_img, "mask_image_url": b64_mask},
            "parameters": {"n": 1}}
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            r = await client.post(_DS_CREATE, headers=headers, json=body)
            if r.status_code >= 400:
                raise AiEditError(
                    f"DashScope 创建任务 HTTP {r.status_code}: {r.text[:300]}")
            task_id = ((r.json().get("output") or {}).get("task_id"))
            if not task_id:
                raise AiEditError(f"DashScope 创建任务失败: {r.text[:300]}")
            deadline = time.time() + timeout
            while time.time() < deadline:
                await asyncio.sleep(3)
                t = await client.get(_DS_TASK.format(task_id), headers=headers)
                if t.status_code >= 400:
                    raise AiEditError(
                        f"DashScope 查询任务 HTTP {t.status_code}: {t.text[:300]}")
                out = t.json().get("output") or {}
                status = out.get("task_status")
                if status == "SUCCEEDED":
                    url = ((out.get("results") or [{}])[0].get("url"))
                    if not url:
                        raise AiEditError(f"DashScope 成功但无结果 URL: {str(out)[:200]}")
                    img_resp = await client.get(url)
                    img_resp.raise_for_status()
                    return img_resp.content
                if status in ("FAILED", "CANCELED"):
                    raise AiEditError(
                        f"DashScope 任务 {status}: {str(out.get('message') or out)[:300]}")
            raise AiEditError(f"DashScope 任务超时（{int(timeout)}s 未完成）")
    except AiEditError:
        raise
    except Exception as exc:
        raise AiEditError(f"DashScope 调用异常: {type(exc).__name__}: {str(exc)[:200]}")


async def ai_edit(image_png: bytes, mask: np.ndarray, prompt: str, *,
                  provider: str = "openai", model: str = "",
                  base_url: str = "", api_key: str = "",
                  reference_b64: str = "",
                  edit_fn: Callable[..., Awaitable[bytes]] | None = None,
                  retries: int = 1) -> dict:
    """云端局部重绘 → {ok, image_png, provider, model, attempts}；失败抛 AiEditError。

    edit_fn(image_png, mask_png, prompt, **kw) 可注入（测试 mock，CI 零网络）。
    provider=openai|dashscope；dashscope 的 mask 语义差异在 _dashscope_edit 内处理。
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        raise AiEditError("编辑指令不能为空")
    if not image_png:
        raise AiEditError("源图为空")
    provider = str(provider or "openai").strip().lower()
    if provider not in ("openai", "dashscope"):
        raise AiEditError(f"未知云端编辑 Provider {provider!r}（可用: openai / dashscope）")
    mask_png = mask_to_openai_png(mask)
    ref_png = base64.b64decode(reference_b64) if reference_b64 else None
    if edit_fn is None:
        if provider == "dashscope":
            key = api_key or _env_key("DASHSCOPE_API_KEY")
            if not key:
                raise AiEditError("未配置 DASHSCOPE_API_KEY（或插件 config ai_edit_api_key）")
            model = model or "wanx2.1-imageedit"

            async def edit_fn(img, msk, prm, **kw):  # noqa: ANN001
                return await _dashscope_edit(img, msk, prm,
                                             model=kw.get("model") or model,
                                             api_key=key)
        else:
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
