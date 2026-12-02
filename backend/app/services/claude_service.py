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
    def __init__(self):
        self.api_key = os.getenv("ANTHROPIC_API_KEY", "")
        self.model = os.getenv("CLAUDE_MODEL", "claude-opus-4-5")
        self._client = None
        self._sdk = None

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
        try:
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.api_key)
            self._sdk = "anthropic"
        except ImportError:
            try:
                from openai import OpenAI
                self._client = OpenAI(
                    api_key=self.api_key,
                    base_url=os.getenv("OPENAI_BASE_URL", "https://api.anthropic.com/v1"))
                self._sdk = "openai"
            except ImportError:
                raise RuntimeError("Instala 'anthropic' (o 'openai') para usar la IA")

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
