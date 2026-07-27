"""
Shared token counting utility.

Uses tiktoken (cl100k_base, a reasonable stand-in encoding for modern LLM
tokenizers) when available, and falls back to a deterministic word-based
approximation (~1.3 tokens/word) if tiktoken isn't installed, so this repo
runs anywhere without hard-requiring extra downloads.
"""

try:
    import tiktoken
    _ENC = tiktoken.get_encoding("cl100k_base")

    def count_tokens(text: str) -> int:
        return len(_ENC.encode(text))

except Exception:
    def count_tokens(text: str) -> int:
        # Rough fallback approximation, deterministic and dependency-free.
        words = text.split()
        return int(len(words) * 1.3)
