"""LLM modules: unified client (Ollama / OpenAI / Gemini / offline), R5 extractor, R6 explainer."""

from .client import LLMClient, get_llm_config
from .extractor import evaluate_extraction_f1, extract_preferences
from .explainer import apply_change_and_reschedule, explain_conflicts, parse_change_request, solve_llm_direct

__all__ = [
    "LLMClient",
    "get_llm_config",
    "extract_preferences",
    "evaluate_extraction_f1",
    "solve_llm_direct",
    "explain_conflicts",
    "parse_change_request",
    "apply_change_and_reschedule",
]
