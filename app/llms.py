import os
from dotenv import load_dotenv
import streamlit as st
from langchain_openai import ChatOpenAI
from langchain_groq import ChatGroq
from langchain_anthropic import ChatAnthropic
from crewai import LLM
from langchain_openai.chat_models.base import BaseChatOpenAI
import litellm
from litellm import completion

DEFAULT_OPENAI_API_BASE = "https://api.openai.com/v1/"
DEFAULT_OPENAI_MODELS = ["gpt-4.1-mini", "gpt-4o-mini", "gpt-4o", "gpt-5-mini", "gpt-5-nano"]
_LITELLM_PROVIDERS = frozenset(
    provider.value if hasattr(provider, "value") else str(provider)
    for provider in getattr(litellm, "provider_list", ())
) | {"openai"}


def _parse_models_env(var_name, default):
    raw = os.getenv(var_name, "")
    models = [model.strip() for model in raw.split(",") if model.strip()]
    return models if models else list(default)


def _is_custom_openai_base(api_base):
    if not api_base:
        return False
    return api_base.strip().rstrip("/") != DEFAULT_OPENAI_API_BASE.rstrip("/")


def normalize_openai_model(model, api_base=None):
    """Ensure OpenAI-compatible/proxy models carry a LiteLLM provider prefix.

    HuggingFace-style model IDs (e.g. ``org/model-name`` on vLLM or RunPod)
    contain a slash whose prefix is not a LiteLLM provider, causing LiteLLM to
    raise ``BadRequestError: LLM Provider NOT provided``. Prepending
    ``openai/`` routes them through the OpenAI-compatible provider while
    preserving the exact model ID sent to ``base_url``.
    """
    model = model.strip()
    if not model:
        return model

    if "/" in model:
        prefix, _, _ = model.partition("/")
        if prefix in _LITELLM_PROVIDERS:
            return model
        return f"openai/{model}"

    if _is_custom_openai_base(api_base):
        return f"openai/{model}"

    return model


def load_secrets_fron_env():
    load_dotenv(override=True)
    if "env_vars" not in st.session_state:
        st.session_state.env_vars = {
            "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY"),
            "OPENAI_API_BASE": (os.getenv("OPENAI_API_BASE") or "").strip() or DEFAULT_OPENAI_API_BASE,
            "GROQ_API_KEY": os.getenv("GROQ_API_KEY"),
            "LMSTUDIO_API_BASE": os.getenv("LMSTUDIO_API_BASE"),
            "ANTHROPIC_API_KEY": os.getenv("ANTHROPIC_API_KEY"),
            "OLLAMA_HOST": os.getenv("OLLAMA_HOST"),
            "XAI_API_KEY": os.getenv("XAI_API_KEY"),
        }
    else:
        st.session_state.env_vars = st.session_state.env_vars
    LLM_CONFIG["OpenAI"]["models"] = _parse_models_env("OPENAI_PROXY_MODELS", DEFAULT_OPENAI_MODELS)
    LLM_CONFIG["Ollama"]["models"] = _parse_models_env("OLLAMA_MODELS", [])

def switch_environment(new_env_vars):
    for key, value in new_env_vars.items():
        if value is not None:
            os.environ[key] = value

def restore_environment():
    for key, value in st.session_state.env_vars.items():
        if value is not None:
            os.environ[key] = value
        elif key in os.environ:
            del os.environ[key]

def safe_pop_env_var(key):
    os.environ.pop(key, None)

def create_openai_llm(model, temperature):
    api_base = (st.session_state.env_vars.get("OPENAI_API_BASE") or "").strip() or DEFAULT_OPENAI_API_BASE
    switch_environment({
        "OPENAI_API_KEY": st.session_state.env_vars.get("OPENAI_API_KEY"),
        "OPENAI_API_BASE": api_base,
    })
    api_key = os.getenv("OPENAI_API_KEY")

    if api_key:
        normalized_model = normalize_openai_model(model, api_base=api_base)
        return LLM(
            model=normalized_model,
            temperature=temperature,
            api_key=api_key,
            base_url=api_base,
        )
    else:
        raise ValueError("OpenAI API key not set in .env file")

def create_anthropic_llm(model, temperature):
    switch_environment({
        "ANTHROPIC_API_KEY": st.session_state.env_vars["ANTHROPIC_API_KEY"],
    })
    api_key = os.getenv("ANTHROPIC_API_KEY")

    if api_key:
        return ChatAnthropic(
            anthropic_api_key=api_key,
            model_name=model,
            temperature=temperature,
            max_tokens=4095,
        )
    else:
        raise ValueError("Anthropic API key not set in .env file")

def create_groq_llm(model, temperature):
    switch_environment({
        "GROQ_API_KEY": st.session_state.env_vars["GROQ_API_KEY"],
    })
    api_key = os.getenv("GROQ_API_KEY")

    if api_key:
        return ChatGroq(groq_api_key=api_key, model_name=model, temperature=temperature, max_tokens=4095)
    else:
        raise ValueError("Groq API key not set in .env file")

def create_ollama_llm(model, temperature):
    host = st.session_state.env_vars["OLLAMA_HOST"]
    if host:
        switch_environment({
            "OPENAI_API_KEY": "ollama",  # Nastaví OpenAI API klíč na "ollama"
            "OPENAI_API_BASE": host,    # Nastaví OpenAI API Base na hodnotu OLLAMA_HOST
        })
        return LLM(model=model, temperature=temperature, base_url=host)
    else:
        raise ValueError("Ollama Host is not set in .env file")


def create_xai_llm(model, temperature):
    host = "https://api.x.ai/v1"
    api_key = st.session_state.env_vars.get("XAI_API_KEY")

    if not api_key:
        raise ValueError("XAI_API_KEY must be set in .env file")

    switch_environment({
        "OPENAI_API_KEY": api_key,
        "OPENAI_API_BASE": host,
    })

    return LLM(
        model=model,
        temperature=temperature,
        api_key=api_key,
        base_url=host
    )

def create_lmstudio_llm(model, temperature):
    switch_environment({
        "OPENAI_API_KEY": "lm-studio",
        "OPENAI_API_BASE": st.session_state.env_vars["LMSTUDIO_API_BASE"],
    })
    api_base = os.getenv("OPENAI_API_BASE")

    if api_base:
        return ChatOpenAI(
            openai_api_key="lm-studio",
            openai_api_base=api_base,
            temperature=temperature,
            max_tokens=4095,
        )
    else:
        raise ValueError("LM Studio API base not set in .env file")

LLM_CONFIG = {
    "OpenAI": {
        "models": _parse_models_env("OPENAI_PROXY_MODELS", DEFAULT_OPENAI_MODELS),
        "create_llm": create_openai_llm,
    },
    "Groq": {
        "models": ["groq/llama3-8b-8192", "groq/llama3-70b-8192", "groq/mixtral-8x7b-32768"],
        "create_llm": create_groq_llm,
    },
    "Ollama": {
        "models": _parse_models_env("OLLAMA_MODELS", []),
        "create_llm": create_ollama_llm,
    },
    "Anthropic": {
        "models": ["claude-3-5-sonnet-20240620","claude-3-7-sonnet-20250219"],
        "create_llm": create_anthropic_llm,
    },
    "LM Studio": {
        "models": ["lms-default"],
        "create_llm": create_lmstudio_llm,
    },
     "Xai": {
        "models": ["xai/grok-2-1212", "xai/grok-beta"],
        "create_llm": create_xai_llm,
    },
}

def llm_providers_and_models():
    return [f"{provider}: {model}" for provider in LLM_CONFIG.keys() for model in LLM_CONFIG[provider]["models"]]

def create_llm(provider_and_model, temperature=0.15):
    # Rozdělit pouze na první výskyt ': ', aby model mohl obsahovat dvojtečku
    if ": " not in provider_and_model:
        raise ValueError("Input string must be in format 'Provider: Model'")
    provider, model = provider_and_model.split(": ", 1)
    create_llm_func = LLM_CONFIG.get(provider, {}).get("create_llm")

    if create_llm_func:
        llm = create_llm_func(model, temperature)
        restore_environment()  # Obnoví původní prostředí po vytvoření LLM
        return llm
    else:
        raise ValueError(f"LLM provider {provider} is not recognized or not supported")
