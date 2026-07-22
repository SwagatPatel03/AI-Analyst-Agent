"""Compatibility imports for services migrated from Groq to NVIDIA NIM."""

from app.utils.nim_client import NIMClient, nim_client


class GroqClient(NIMClient):
    """Deprecated compatibility alias; all requests are sent to NVIDIA NIM."""


groq_client = nim_client
