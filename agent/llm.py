import base64
import json
import os
import re
import time
from openai import OpenAI
from .config import LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_VISION_MODEL, LLM_TIMEOUT


class FatalAPIError(Exception):
    """API错误不可重试：余额不足、配额用尽、认证失败、模型不存在等。"""

    pass


# 致命错误关键词，命中则立即中止，不重试
_FATAL_KEYWORDS = [
    "余额",
    "balance",
    "quota",
    "insufficient",
    "认证",
    "auth",
    "unauthorized",
    "401",
    "403",
    "model not found",
    "不存在",
    "invalid model",
    "rate limit",
    "频率",
    "too many requests",
    "429",
    "服务不可用",
    "service unavailable",
    "503",
]


def _is_fatal_error(err_str: str) -> bool:
    lower = err_str.lower()
    for kw in _FATAL_KEYWORDS:
        if kw in lower:
            return True
    # 智谱特有错误码：余额不足 1302/1303，频率限制 1112
    for code in ["1302", "1303", "1112", "1210", "1211"]:
        if (
            f"code: '{code}'" in err_str
            or f"'code': '{code}'" in err_str
            or f"code.{code}" in err_str
        ):
            return True
    return False


class LLM:
    def __init__(self):
        self.client = OpenAI(
            base_url=LLM_BASE_URL,
            api_key=LLM_API_KEY,
            timeout=LLM_TIMEOUT,
        )
        self.model = LLM_MODEL
        self.vision_model = LLM_VISION_MODEL
        self.history = []
        self.enable_thinking = os.environ.get("LLM_ENABLE_THINKING", "0") == "1"

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        use_history: bool = False,
        json_mode: bool = False,
    ) -> str:
        messages = [{"role": "system", "content": system_prompt}]
        if use_history:
            messages.extend(self.history)
        messages.append({"role": "user", "content": user_prompt})

        kwargs = dict(
            model=self.model,
            messages=messages,
            temperature=0.3,
            max_tokens=16384,
        )
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if not self.enable_thinking:
            kwargs["extra_body"] = {"enable_thinking": False}
            kwargs["max_tokens"] = 8192
        try:
            resp = self.client.chat.completions.create(**kwargs)
        except Exception as e:
            if _is_fatal_error(str(e)):
                raise FatalAPIError(f"[致命错误]API不可用，已中止: {e}") from e
            raise
        content = resp.choices[0].message.content.strip()
        self.history.append({"role": "user", "content": user_prompt})
        self.history.append({"role": "assistant", "content": content})
        return content

    def vision(self, system_prompt: str, user_prompt: str, image_paths: list) -> str:
        content_parts = [{"type": "text", "text": user_prompt}]
        for path in image_paths:
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            ext = path.rsplit(".", 1)[-1].lower()
            mime = {
                "png": "image/png",
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "webp": "image/webp",
            }.get(ext, "image/png")
            content_parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"},
                }
            )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content_parts},
        ]
        resp = self.client.chat.completions.create(
            model=self.vision_model,
            messages=messages,
            temperature=0.3,
        )
        return resp.choices[0].message.content.strip()

    def vision_json(
        self, system_prompt: str, user_prompt: str, image_paths: list
    ) -> dict:
        raw = self.vision(system_prompt, user_prompt, image_paths)
        return self._extract_json(raw)

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        use_history: bool = False,
        retries: int = 2,
    ) -> dict:
        last_err = {"error": "未执行"}
        for attempt in range(retries + 1):
            try:
                raw = self.chat(system_prompt, user_prompt, use_history, json_mode=True)
            except FatalAPIError:
                raise
            except Exception as e:
                err_str = str(e)
                if _is_fatal_error(err_str):
                    raise FatalAPIError(f"[致命错误]API不可用，已中止: {e}") from e
                if "response_format" in err_str or "json" in err_str.lower():
                    try:
                        raw = self.chat(
                            system_prompt, user_prompt, use_history, json_mode=False
                        )
                    except FatalAPIError:
                        raise
                    except Exception as e2:
                        err2_str = str(e2)
                        if _is_fatal_error(err2_str):
                            raise FatalAPIError(
                                f"[致命错误]API不可用，已中止: {e2}"
                            ) from e2
                        last_err = {"error": f"API调用失败: {e2}"}
                        if attempt < retries:
                            time.sleep(2 * (attempt + 1))
                        continue
                else:
                    last_err = {"error": f"API调用失败: {e}"}
                    if attempt < retries:
                        time.sleep(2 * (attempt + 1))
                    continue
            result = self._extract_json(raw)
            if "error" not in result:
                return result
            last_err = result
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
        return last_err

    def _extract_json(self, text: str) -> dict:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            snippet = m.group()
            try:
                return json.loads(snippet)
            except json.JSONDecodeError:
                pass
            repaired = self._repair_json(snippet)
            if repaired is not None:
                return repaired

        cleaned = re.sub(r"```(?:json)?\s*", "", text)
        cleaned = re.sub(r"```\s*$", "", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            repaired = self._repair_json(cleaned)
            if repaired is not None:
                return repaired

        score_m = re.search(r'"?score"?\s*[:：]\s*(\d+)', text)
        if score_m:
            findings_m = re.findall(r'"([^"]{5,})"', text)
            return {
                "score": int(score_m.group(1)),
                "findings": findings_m[:5] if findings_m else [],
                "evidence": "",
            }

        return {"error": "JSON解析失败", "raw": text[:500]}

    def _repair_json(self, snippet: str) -> dict | None:
        s = snippet
        s = s.replace("\u201c", '"').replace("\u201d", '"')
        s = s.replace("\u2018", "'").replace("\u2019", "'")
        s = s.replace("，", ",").replace("：", ":")
        s = re.sub(r",\s*([}\]])", r"\1", s)
        s = re.sub(r'"\s*\n\s*"', '", "', s)
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            return None

    def clear_history(self):
        self.history = []

    def test_connection(self):
        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": "Hi"}],
                max_tokens=5,
            )
            reply = resp.choices[0].message.content.strip()
            return True, f"OK  model={self.model}  reply={reply!r}"
        except Exception as e:
            return False, str(e)
