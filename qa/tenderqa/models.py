"""Gemini models behind LangChain interfaces: embeddings (gemini-embedding-001) and the chat model.

The key comes from GEMINI_API_KEY, or on AWS Lambda from the SSM SecureString named in GEMINI_KEY_PARAM.
"""
import math
import os
import time
from functools import lru_cache

from langchain_core.embeddings import Embeddings
from langchain_core.rate_limiters import InMemoryRateLimiter

EMBED_MODEL = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")
CHAT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
DIM = 768


@lru_cache
def gemini_key() -> str:
    import re
    if os.environ.get("GEMINI_API_KEY"):
        raw = os.environ["GEMINI_API_KEY"]
    else:
        import boto3  # only on AWS
        raw = boto3.client("ssm").get_parameter(Name=os.environ["GEMINI_KEY_PARAM"], WithDecryption=True)["Parameter"]["Value"]
    return re.sub(r"[^A-Za-z0-9._-]", "", raw.replace("\x1b[200~", "").replace("\x1b[201~", ""))


class DailyQuotaUsed(RuntimeError):
    """Google's free tier allows 1,000 embedded texts per day per project; it resets at midnight Pacific (10:00 SAST)."""


class GeminiEmbeddings(Embeddings):
    """gemini-embedding-001 cut to 768 dimensions (re-normalised, as Google advises for truncated vectors)."""

    # Free tier: 30,000 embedding tokens per minute. Batches stay small and a rolling one-minute budget
    # (tokens estimated as characters / 3) keeps every request under the cap instead of retrying into it.
    TOKENS_PER_MIN = int(os.environ.get("GEMINI_EMBED_TPM", "24000"))

    def __init__(self, model: str = EMBED_MODEL, dim: int = DIM, batch: int = 8):
        from google import genai
        self.client, self.model, self.dim, self.batch = genai.Client(api_key=gemini_key()), model, dim, batch
        self.sent = []  # (time, estimated tokens)

    def _pace(self, tokens):
        while True:
            now = time.time()
            self.sent = [(t, n) for t, n in self.sent if now - t < 60]
            if not self.sent or sum(n for _, n in self.sent) + tokens <= self.TOKENS_PER_MIN:
                self.sent.append((now, tokens))
                return
            time.sleep(61 - (now - self.sent[0][0]))

    def _embed(self, texts, task):
        from google.genai import types
        out = []
        for i in range(0, len(texts), self.batch):
            part = texts[i:i + self.batch]
            self._pace(sum(len(t) for t in part) // 3 + 1)
            for attempt in range(7):
                try:
                    r = self.client.models.embed_content(
                        model=self.model, contents=part,
                        config=types.EmbedContentConfig(task_type=task, output_dimensionality=self.dim))
                    break
                except Exception as e:  # per-minute 429s: back off and retry; per-day: stop
                    if "PerDay" in str(e):
                        raise DailyQuotaUsed("The free daily embedding quota is used up; it resets at 10:00 SAST.") from e
                    if attempt == 6:
                        raise
                    time.sleep(min(90, 5 * 2 ** attempt))
            for e in r.embeddings:
                n = math.sqrt(sum(v * v for v in e.values)) or 1.0
                out.append([v / n for v in e.values])
        return out

    def embed_documents(self, texts):
        return self._embed(list(texts), "RETRIEVAL_DOCUMENT")

    def embed_query(self, text):
        return self._embed([text], "RETRIEVAL_QUERY")[0]


# One limiter for every chat call in the process keeps us under the free-tier requests-per-minute cap.
_LIMIT = InMemoryRateLimiter(requests_per_second=float(os.environ.get("GEMINI_RPS", "0.2")), max_bucket_size=2)


def chat(model: str = CHAT_MODEL, temperature: float = 0.0):
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(model=model, temperature=temperature, google_api_key=gemini_key(),
                                  rate_limiter=_LIMIT, max_retries=6)
