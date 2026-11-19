"""Unified LLM client supporting Ollama local, OpenAI API, Gemini API, and offline mode."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional


def _load_dotenv() -> None:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env_path = os.path.join(root, ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def get_llm_config(overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    _load_dotenv()
    ov = overrides or {}
    return {
        "provider": str(ov.get("provider") or os.environ.get("LLM_PROVIDER", "offline")).lower(),
        "ollama_url": str(ov.get("ollama_url") or os.environ.get("OLLAMA_URL", "http://localhost:11434")),
        "ollama_model": str(ov.get("ollama_model") or os.environ.get("OLLAMA_MODEL", "llama3.1")),
        "openai_api_key": str(ov.get("openai_api_key") or os.environ.get("OPENAI_API_KEY", "")),
        "openai_model": str(ov.get("openai_model") or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")),
        "openai_base_url": str(ov.get("openai_base_url") or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")),
        "gemini_api_key": str(ov.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY", "")),
        "gemini_model": str(ov.get("gemini_model") or os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")),
        "timeout": float(ov.get("timeout") or os.environ.get("LLM_TIMEOUT", "30")),
    }


class LLMClient:
    """Thin HTTP client for Ollama, OpenAI, and Gemini with clean offline fallback."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.cfg = get_llm_config(config)

    @property
    def provider(self) -> str:
        return self.cfg["provider"]

    def is_live_available(self) -> bool:
        p = self.provider
        if p == "ollama":
            return True
        if p == "openai":
            return bool(self.cfg["openai_api_key"])
        if p == "gemini":
            return bool(self.cfg["gemini_api_key"])
        return False

    def complete(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> Dict[str, Any]:
        """Return {'ok': bool, 'text': str, 'provider_used': str, 'error': str|None}."""
        p = self.provider
        if p == "offline" or not self.is_live_available():
            return {"ok": False, "text": "", "provider_used": "offline", "error": None}

        try:
            if p == "ollama":
                return self._call_ollama(system_prompt, user_prompt, json_mode)
            if p == "openai":
                return self._call_openai(system_prompt, user_prompt, json_mode)
            if p == "gemini":
                return self._call_gemini(system_prompt, user_prompt, json_mode)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "text": "", "provider_used": "offline_fallback", "error": str(exc)}

        return {"ok": False, "text": "", "provider_used": "offline", "error": f"Proveedor desconocido: {p}"}

    def _post_json(self, url: str, body: Dict[str, Any], headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.cfg["timeout"]) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _call_ollama(self, system_prompt: str, user_prompt: str, json_mode: bool) -> Dict[str, Any]:
        url = self.cfg["ollama_url"].rstrip("/") + "/api/chat"
        payload: Dict[str, Any] = {
            "model": self.cfg["ollama_model"],
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"
        res = self._post_json(url, payload)
        text = res.get("message", {}).get("content", "")
        return {"ok": bool(text), "text": text, "provider_used": f"ollama:{self.cfg['ollama_model']}", "error": None}

    def _call_openai(self, system_prompt: str, user_prompt: str, json_mode: bool) -> Dict[str, Any]:
        url = self.cfg["openai_base_url"].rstrip("/") + "/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.cfg["openai_model"],
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        res = self._post_json(url, payload, headers={"Authorization": f"Bearer {self.cfg['openai_api_key']}"})
        text = res["choices"][0]["message"]["content"]
        return {"ok": True, "text": text, "provider_used": f"openai:{self.cfg['openai_model']}", "error": None}

    def _call_gemini(self, system_prompt: str, user_prompt: str, json_mode: bool) -> Dict[str, Any]:
        model = self.cfg["gemini_model"]
        key = self.cfg["gemini_api_key"]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        payload: Dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.1},
        }
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        res = self._post_json(url, payload)
        text = res["candidates"][0]["content"]["parts"][0]["text"]
        return {"ok": True, "text": text, "provider_used": f"gemini:{model}", "error": None}
