from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.error
import urllib.request
from typing import Any

from config import OLLAMA_EMBEDDING_MODEL, OLLAMA_EMBEDDING_URL, MEMORY_EMBEDDING_DIM


_EMBED_CACHE: dict[str, list[float]] = {}


def _tokenize(text: Any) -> list[str]:
    return re.findall(r"[\u4e00-\u9fff]{1,8}|[A-Za-z0-9_]+", str(text or ""))


def normalize_embedding(vector: list[float], dim: int | None = None) -> list[float]:
    clean = [float(item) for item in (vector or [])]
    if dim and len(clean) > dim:
        clean = clean[:dim]
    norm = math.sqrt(sum(item * item for item in clean))
    if norm <= 0:
        return clean
    return [item / norm for item in clean]


def _fallback_hash_embedding(text: str, dim: int = MEMORY_EMBEDDING_DIM) -> list[float]:
    buckets = [0.0] * max(8, dim)
    for token in _tokenize(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % len(buckets)
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        buckets[bucket] += sign
    return normalize_embedding(buckets, dim=dim)


def build_embedding_text(memory_type: str, memory_key: str, memory_value: str) -> str:
    parts = [
        f"type={str(memory_type or '').strip()}",
        f"key={str(memory_key or '').strip()}",
        f"value={str(memory_value or '').strip()}",
    ]
    return " | ".join([part for part in parts if part.strip()])


def hash_embedding_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def embed_text_sync(text: str, model: str | None = None) -> tuple[list[float], str]:
    clean_text = str(text or "").strip()
    if not clean_text:
        return [], "empty"
    cache_key = f"{model or OLLAMA_EMBEDDING_MODEL}::{hash_embedding_text(clean_text)}"
    if cache_key in _EMBED_CACHE:
        return _EMBED_CACHE[cache_key], model or OLLAMA_EMBEDDING_MODEL

    payload = {
        "model": model or OLLAMA_EMBEDDING_MODEL,
        "prompt": clean_text,
    }
    request = urllib.request.Request(
        OLLAMA_EMBEDDING_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = json.loads(response.read().decode("utf-8"))
            vector = body.get("embedding")
            if not isinstance(vector, list) and isinstance(body.get("embeddings"), list) and body.get("embeddings"):
                vector = body["embeddings"][0]
            if isinstance(vector, list) and vector:
                normalized = normalize_embedding(vector, dim=None)
                _EMBED_CACHE[cache_key] = normalized
                return normalized, payload["model"]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, OSError):
        pass

    normalized = _fallback_hash_embedding(clean_text, dim=MEMORY_EMBEDDING_DIM)
    _EMBED_CACHE[cache_key] = normalized
    return normalized, "hash-fallback"


async def embed_text_async(text: str, model: str | None = None) -> tuple[list[float], str]:
    clean_text = str(text or "").strip()
    if not clean_text:
        return [], "empty"
    cache_key = f"{model or OLLAMA_EMBEDDING_MODEL}::{hash_embedding_text(clean_text)}"
    if cache_key in _EMBED_CACHE:
        return _EMBED_CACHE[cache_key], model or OLLAMA_EMBEDDING_MODEL

    payload = {
        "model": model or OLLAMA_EMBEDDING_MODEL,
        "prompt": clean_text,
    }
    try:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.post(
                OLLAMA_EMBEDDING_URL,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                body = await response.json()
                vector = body.get("embedding")
                if not isinstance(vector, list) and isinstance(body.get("embeddings"), list) and body.get("embeddings"):
                    vector = body["embeddings"][0]
                if isinstance(vector, list) and vector:
                    normalized = normalize_embedding(vector, dim=None)
                    _EMBED_CACHE[cache_key] = normalized
                    return normalized, payload["model"]
    except Exception:
        pass

    normalized = _fallback_hash_embedding(clean_text, dim=MEMORY_EMBEDDING_DIM)
    _EMBED_CACHE[cache_key] = normalized
    return normalized, "hash-fallback"


def build_api_embedding_text(api_meta: dict) -> str:
    description = str(api_meta.get("description") or "")
    api_path = str(api_meta.get("api_path") or "")
    params = api_meta.get("params") or []
    output_fields = api_meta.get("output_fields") or []

    parts = [api_path, description]
    for param in params[:20]:
        name = str(param.get("name") or "")
        desc = str(param.get("description") or "")
        if name:
            parts.append(name)
        if desc:
            parts.append(desc)
    for field in output_fields[:10]:
        name = str(field.get("name") or "")
        desc = str(field.get("description") or "")
        if name:
            parts.append(name)
        if desc:
            parts.append(desc)
    return " | ".join([part for part in parts if part.strip()])


def cosine_similarity(vec1: list[float], vec2: list[float]) -> float:
    if not vec1 or not vec2:
        return 0.0
    size = min(len(vec1), len(vec2))
    if size <= 0:
        return 0.0
    return float(sum(float(vec1[index]) * float(vec2[index]) for index in range(size)))
