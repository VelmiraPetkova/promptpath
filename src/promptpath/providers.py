# promptpath: ignore-file (this file names providers on purpose)
"""Catalog of AI providers: how to recognise them in code and where they are headquartered.

The "hq" field is the country of the company that operates the service. That is
what decides which governments can compel it to hand over data, which is not
necessarily the same as where the servers are. This is an indicator for
engineers, not legal advice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

US = "US"
EU = "EU"
LOCAL = "LOCAL"
OTHER = "OTHER"


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    company: str
    hq: str            # country of the operating company
    zone: str          # US / EU / OTHER / LOCAL
    endpoints: tuple[str, ...] = ()   # regexes for hostnames / URLs
    sdks: tuple[str, ...] = ()        # regexes for imports / packages
    env_keys: tuple[str, ...] = ()    # env var names that imply this provider
    note: str = ""


PROVIDERS: tuple[Provider, ...] = (
    Provider(
        "openai", "OpenAI API", "OpenAI", "United States", US,
        endpoints=(r"api\.openai\.com",),
        sdks=(
            r"^\s*(?:from|import)\s+openai\b",
            r"""(?:from\s+|require\()\s*['"]openai['"]""",
            r"github\.com/openai/openai-go",
            r"github\.com/sashabaranov/go-openai",
            r"^\s*(?:from|import)\s+langchain_openai\b",
            r"""['"]@langchain/openai['"]""",
        ),
        env_keys=("OPENAI_API_KEY",),
        note="SDK default endpoint is api.openai.com unless base_url / OPENAI_BASE_URL is set",
    ),
    Provider(
        "azure-openai", "Azure OpenAI", "Microsoft", "United States", US,
        endpoints=(r"[\w.-]+\.openai\.azure\.com", r"[\w.-]+\.cognitiveservices\.azure\.com",
                   r"[\w.-]+\.services\.ai\.azure\.com"),
        sdks=(r"\bAzureOpenAI\b", r"""['"]@azure/openai['"]"""),
        env_keys=("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY"),
        note="An EU region keeps data in the EU, but the operator is a US company",
    ),
    Provider(
        "bedrock", "Amazon Bedrock", "Amazon", "United States", US,
        endpoints=(r"bedrock-runtime\.[\w-]+\.amazonaws\.com", r"bedrock\.[\w-]+\.amazonaws\.com"),
        sdks=(r"""['"]bedrock-runtime['"]""", r"@aws-sdk/client-bedrock", r"^\s*(?:from|import)\s+langchain_aws\b"),
        note="An EU region keeps data in the EU, but the operator is a US company",
    ),
    Provider(
        "google", "Google Gemini / Vertex AI", "Google", "United States", US,
        endpoints=(r"generativelanguage\.googleapis\.com", r"[\w-]*aiplatform\.googleapis\.com"),
        sdks=(r"^\s*(?:from|import)\s+google\.generativeai\b", r"^\s*from\s+google\s+import\s+genai\b",
              r"^\s*(?:from|import)\s+vertexai\b", r"@google/generative-ai", r"@google/genai",
              r"^\s*(?:from|import)\s+langchain_google"),
        env_keys=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    ),
    Provider(
        "anthropic", "Anthropic API", "Anthropic", "United States", US,
        endpoints=(r"api\.anthropic\.com",),
        sdks=(r"^\s*(?:from|import)\s+anthropic\b", r"@anthropic-ai/sdk", r"^\s*(?:from|import)\s+langchain_anthropic\b"),
        env_keys=("ANTHROPIC_API_KEY",),
    ),
    Provider("groq", "Groq", "Groq", "United States", US,
             endpoints=(r"api\.groq\.com",), sdks=(r"^\s*(?:from|import)\s+groq\b", r"groq-sdk"),
             env_keys=("GROQ_API_KEY",)),
    Provider("together", "Together AI", "Together AI", "United States", US,
             endpoints=(r"api\.together\.(?:xyz|ai)",), env_keys=("TOGETHER_API_KEY",)),
    Provider("openrouter", "OpenRouter", "OpenRouter", "United States", US,
             endpoints=(r"openrouter\.ai/api",), env_keys=("OPENROUTER_API_KEY",)),
    Provider("huggingface", "Hugging Face Inference", "Hugging Face", "United States", US,
             endpoints=(r"api-inference\.huggingface\.co", r"router\.huggingface\.co"),
             env_keys=("HF_TOKEN", "HUGGINGFACEHUB_API_TOKEN")),
    Provider("xai", "xAI API", "xAI", "United States", US,
             endpoints=(r"api\.x\.ai",), env_keys=("XAI_API_KEY",)),
    Provider("perplexity", "Perplexity API", "Perplexity", "United States", US,
             endpoints=(r"api\.perplexity\.ai",), env_keys=("PERPLEXITY_API_KEY",)),
    Provider(
        "mistral", "Mistral AI", "Mistral AI", "France", EU,
        endpoints=(r"api\.mistral\.ai",),
        sdks=(r"^\s*(?:from|import)\s+mistralai\b", r"@mistralai/mistralai"),
        env_keys=("MISTRAL_API_KEY",),
    ),
    Provider("aleph-alpha", "Aleph Alpha", "Aleph Alpha", "Germany", EU,
             endpoints=(r"api\.aleph-alpha\.com",), sdks=(r"^\s*(?:from|import)\s+aleph_alpha_client\b",)),
    Provider("cohere", "Cohere", "Cohere", "Canada", OTHER,
             endpoints=(r"api\.cohere\.(?:ai|com)",), sdks=(r"^\s*(?:from|import)\s+cohere\b", r"cohere-ai"),
             env_keys=("COHERE_API_KEY", "CO_API_KEY")),
    Provider("deepseek", "DeepSeek API", "DeepSeek", "China", OTHER,
             endpoints=(r"api\.deepseek\.com",), env_keys=("DEEPSEEK_API_KEY",)),
    Provider(
        "local", "Local / in-cluster endpoint", "you", "your perimeter", LOCAL,
        endpoints=(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+)?",
                   r"https?://[\w.-]+\.svc(?:\.cluster\.local)?(?::\d+)?"),
        note="Prompts stay on infrastructure you control",
    ),
)

_COMPILED = [
    (p, [re.compile(rx, re.I) for rx in p.endpoints], [re.compile(rx, re.M) for rx in p.sdks])
    for p in PROVIDERS
]

LOCAL_URL = re.compile(PROVIDERS[-1].endpoints[0], re.I)
LOCAL_SVC = re.compile(PROVIDERS[-1].endpoints[1], re.I)


def by_id(pid: str) -> Provider:
    return next(p for p in PROVIDERS if p.id == pid)


def compiled():
    return _COMPILED


def is_local_url(value: str) -> bool:
    return bool(LOCAL_URL.search(value) or LOCAL_SVC.search(value))
