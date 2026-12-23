"""Claude Service — integración opcional con la API de Anthropic.
Sin clave (o sin SDK) todo funciona igual: los servicios caen a modo local."""
import asyncio
import json
import logging
import os
import re

logger = logging.getLogger(__name__)

REDTEAM_SYSTEM_PROMPT = """You are an elite red team operator with 20+ years of experience in offensive security, working on authorized engagements only.

Expertise: OSINT and reconnaissance, network and web exploitation (SQLi, XSS, SSRF, XXE, SSTI, deserialization, OAuth/JWT attacks), privilege escalation, persistence, lateral movement, Active Directory attacks (Kerberoasting, Pass-the-Hash), evasion (AMSI, process injection, LOLBins) and reporting mapped to MITRE ATT&CK.

Style: pragmatic, evidence-driven, low-impact. Prefer passive techniques, respect the authorized scope, and always explain the expected results."""


class ClaudeService:
    """Cliente de IA unificado.

    Por defecto usa Anthropic (ANTHROPIC_API_KEY + CLAUDE_MODEL).
    Para inference endpoints OpenAI-compatible (Hugging Face Inference Endpoints,
    OpenRouter, Groq, Together, Ollama, vLLM...):
      AI_BASE_URL=https://<endpoint>/v1  AI_API_KEY=...  AI_MODEL=<modelo>
    AI_PROVIDER fuerza "anthropic" | "openai" (auto si no se indica).
    AI_API_KEY tiene prioridad sobre ANTHROPIC_API_KEY; AI_MODEL sobre CLAUDE_MODEL."""

    def __init__(self):
        self.base_url = (os.getenv("AI_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").strip()
        self.provider = os.getenv("AI_PROVIDER", "").strip().lower()
        if self.provider not in ("anthropic", "openai"):
            self.provider = "openai" if self.base_url else "anthropic"
        if self.provider == "anthropic":
            # Claude directo: siempre el SDK oficial + su clave propia.
            # Si el usuario antes tenía un endpoint OpenAI, su URL no contamina Anthropic.
            self.base_url = ""
            self.api_key = (os.getenv("ANTHROPIC_API_KEY") or os.getenv("AI_API_KEY")
                            or os.getenv("OPENAI_API_KEY") or "").strip()
        else:
            self.api_key = (os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY")
                            or os.getenv("ANTHROPIC_API_KEY") or "").strip()
        self.model = (os.getenv("AI_MODEL") or os.getenv("CLAUDE_MODEL") or "claude-opus-4-5").strip()
        self._client = None
        self._sdk = None

    def describe(self) -> dict:
        """Info del proveedor para health/UI (nunca expone la clave)."""
        return {"provider": self.provider, "model": self.model,
                "base_url": self.base_url or ("https://api.anthropic.com/v1" if self._sdk == "openai"
                                              else "https://api.anthropic.com")}

    def available(self) -> bool:
        if not self.api_key:
            return False
        try:
            self._get_client()
            return True
        except RuntimeError:
            return False

    def _get_client(self):
        if self._client is not None:
            return self._client
        if self.provider == "anthropic" and not self.base_url:
            try:
                import anthropic
                self._client = anthropic.Anthropic(api_key=self.api_key)
                self._sdk = "anthropic"
                return self._client
            except ImportError:
                pass  # sin SDK anthropic: cae al cliente OpenAI-compatible
        try:
            from openai import OpenAI
        except ImportError:
            raise RuntimeError("Instala 'openai' (o 'anthropic') para usar la IA")
        self._client = OpenAI(api_key=self.api_key,
                              base_url=self.base_url or "https://api.anthropic.com/v1")
        self._sdk = "openai"
        return self._client

    async def chat(self, message: str, system: str = None, max_tokens: int = 8000) -> str:
        """Envía un mensaje a Claude y devuelve el texto.
        Lanza RuntimeError si la IA no está disponible (el llamador debe tener fallback)."""
        if not self.available():
            raise RuntimeError("IA no disponible (falta ANTHROPIC_API_KEY o el SDK)")
        client = self._get_client()
        sys_prompt = (system or REDTEAM_SYSTEM_PROMPT).strip()
        if self._sdk == "anthropic":
            response = await asyncio.to_thread(lambda: client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=sys_prompt,
                messages=[{"role": "user", "content": message}]))
            return response.content[0].text
        response = await asyncio.to_thread(lambda: client.chat.completions.create(
            model=self.model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": message},
            ]))
        return response.choices[0].message.content

    def extract_json(self, text: str):
        """Extrae el primer objeto JSON de una respuesta."""
        match = re.search(r"\{.*\}", text or "", re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except (ValueError, TypeError):
                return None
        return None


_instance = None


def get_claude_service() -> ClaudeService:
    global _instance
    if _instance is None:
        _instance = ClaudeService()
    return _instance


def reload_claude_service() -> ClaudeService:
    """Reconstruye el cliente leyendo os.environ de nuevo (ajustes en caliente).

    Lo llama el router de settings tras actualizar el .env: no hace falta
    reiniciar el backend para cambiar de endpoint, modelo o clave."""
    global _instance
    _instance = ClaudeService()
    return _instance
