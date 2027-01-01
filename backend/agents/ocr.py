"""Hermes OCR — dedicated text extraction from images (G-46 2/2).

Same thin-wrapper shape as `HermesEyesAgent` (images travel on the user
message's `images` field, Ollama's own multimodal convention). Distinct
role on purpose: `vision` (Hermes Eyes) describes and reasons about an
image, `ocr` (LightOnOCR-2-1B) is tuned for faithful raw text recovery —
measured 2026-09-27 on a real rendered page of this repo's own CLAUDE.md,
verbatim and accurate. Not wired into
`backend/documents/extractor.py::_extract_image`, which stays synchronous
and side-effect-free by design — this agent is reached through
`extract_text_from_image` (backend/mcp_server/server.py), the same
"separate tool" shape `analyze_image` already uses for vision.
"""
from __future__ import annotations

from collections.abc import AsyncIterator

from backend.agents.base_agent import BaseAgent
from backend.core.router import RoutingDecision

DEFAULT_OCR_PROMPT = (
    "Extract all text from this image verbatim, preserving line breaks "
    "and structure. Do not describe, summarize, or comment — transcribe only."
)


class HermesOcrAgent(BaseAgent):
    name = "hermes_ocr"

    @property
    def default_task_type(self) -> str:
        return "ocr"

    async def extract(
        self,
        images: list[str],
        *,
        prompt: str = DEFAULT_OCR_PROMPT,
        context: str = "",
    ) -> tuple[RoutingDecision, AsyncIterator[str]]:
        """Extract text from one or more images (base64-encoded, no data
        URI prefix). `context` is background the model should know (e.g.
        what document this page belongs to)."""
        if not images:
            raise ValueError("extract() requires at least one image")

        messages = [
            {"role": "system", "content": self._build_system_prompt(context)},
            {"role": "user", "content": prompt, "images": images},
        ]
        return await self.respond(messages, task_type=self.default_task_type)

    @staticmethod
    def _build_system_prompt(context: str) -> str:
        prompt = (
            "You are Hermes OCR, a dedicated text-extraction agent. Transcribe "
            "exactly what is written in the attached image(s) — no paraphrasing, "
            "no summarizing, no commentary."
        )
        if context:
            prompt += f"\n\nBackground context:\n{context}"
        return prompt
