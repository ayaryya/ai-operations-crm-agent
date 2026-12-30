import httpx
import os


class OllamaClient:
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 120.0,
    ):
        self.base_url = (base_url or os.environ["OLLAMA_BASE_URL"]).rstrip("/")
        self.model = model or os.getenv("OLLAMA_MODEL", "qwen3:8b")
        self.timeout = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", str(timeout)))

    def chat(
        self,
        messages: list[dict],
        format: str | dict | None = None,
    ) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            # The planner's instructions alone nearly fill the default 4096; a long message would push some out.
            "options": {"num_ctx": int(os.getenv("OLLAMA_NUM_CTX", "8192"))},
        }

        if os.getenv("OLLAMA_THINK") is not None:
            payload["think"] = os.environ["OLLAMA_THINK"].lower() == "true"
        if format is not None:
            payload["format"] = format
            # Structured decisions (tool choice, SQL) must be repeatable, not creative.
            payload["options"]["temperature"] = 0

        response = httpx.post(
            f"{self.base_url}/api/chat",
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        data = response.json()
        return data["message"]["content"]
