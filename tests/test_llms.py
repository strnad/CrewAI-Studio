"""Regression tests for custom OpenAI-compatible / vLLM / RunPod LLM routing.

Covers issue #58: configuring an OpenAI-compatible endpoint (such as RunPod
serverless vLLM) with a HuggingFace-style model name like
``TheMindExpansionNetwork/Torque_14B_MED_0.1-AWQ-4bit`` failed in LiteLLM with
``BadRequestError: LLM Provider NOT provided`` because ``create_openai_llm``
passed the unprefixed model string straight through to CrewAI/LiteLLM.

Run from the repository root:
    pytest tests/test_llms.py
"""

import os
import sys
import types
from pathlib import Path
from unittest.mock import patch

import litellm
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import llms  # noqa: E402
from pg_export_crew import EXPORT_LLMS_PY  # noqa: E402


RUNPOD_BASE_URL = "https://api.runpod.ai/v2/test-endpoint/openai/v1"
RUNPOD_MODEL = "TheMindExpansionNetwork/Torque_14B_MED_0.1-AWQ-4bit"


class _AttrDict(dict):
    """Minimal stand-in for streamlit.session_state during unit tests."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name, value):
        self[name] = value


@pytest.fixture
def isolated_env(monkeypatch):
    """Isolate environment variables, st.session_state, and LLM_CONFIG."""
    saved_openai_models = list(llms.LLM_CONFIG["OpenAI"]["models"])
    saved_ollama_models = list(llms.LLM_CONFIG["Ollama"]["models"])

    state = _AttrDict()
    monkeypatch.setattr(llms.st, "session_state", state)
    for key in (
        "OPENAI_API_KEY",
        "OPENAI_API_BASE",
        "OPENAI_PROXY_MODELS",
        "OLLAMA_HOST",
        "OLLAMA_MODELS",
        "GROQ_API_KEY",
        "ANTHROPIC_API_KEY",
        "LMSTUDIO_API_BASE",
        "XAI_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)

    yield state

    llms.LLM_CONFIG["OpenAI"]["models"] = saved_openai_models
    llms.LLM_CONFIG["Ollama"]["models"] = saved_ollama_models


class TestNormalizeOpenAIModel:
    @pytest.mark.parametrize(
        "model",
        ["gpt-4.1-mini", "gpt-4o-mini", "gpt-4o", "gpt-5-mini", "gpt-5-nano"],
    )
    def test_standard_openai_models_unchanged_with_default_base(self, model):
        assert llms.normalize_openai_model(model) == model
        assert (
            llms.normalize_openai_model(model, "https://api.openai.com/v1/")
            == model
        )
        assert (
            llms.normalize_openai_model(model, "https://api.openai.com/v1")
            == model
        )

    @pytest.mark.parametrize(
        "model",
        [
            RUNPOD_MODEL,
            "meta-llama/Llama-3.1-8B-Instruct",
            "Qwen/Qwen2.5-72B-Instruct",
            "mistralai/Mistral-7B-Instruct-v0.3",
            "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
            "google/gemma-2-9b-it",
        ],
    )
    def test_huggingface_style_models_get_openai_prefix(self, model):
        normalized = llms.normalize_openai_model(model, RUNPOD_BASE_URL)
        assert normalized == f"openai/{model}"

        resolved_model, provider, _, resolved_base = litellm.get_llm_provider(
            model=normalized,
            api_base=RUNPOD_BASE_URL,
        )
        assert resolved_model == model
        assert provider == "openai"
        assert resolved_base == RUNPOD_BASE_URL

    @pytest.mark.parametrize(
        "model",
        [
            f"openai/{RUNPOD_MODEL}",
            "openai/gpt4o",
            "openai/gpt-4o",
            f"hosted_vllm/{RUNPOD_MODEL}",
            "openrouter/meta-llama/llama-3.1-8b-instruct",
            "together_ai/Qwen/Qwen2.5-72B-Instruct",
        ],
    )
    def test_explicit_litellm_provider_prefix_is_not_double_prefixed(self, model):
        normalized = llms.normalize_openai_model(model, RUNPOD_BASE_URL)
        assert normalized == model
        assert not normalized.startswith("openai/openai/")

    def test_bare_model_on_custom_base_url_gets_openai_prefix(self):
        assert (
            llms.normalize_openai_model("my-custom-vllm-model", RUNPOD_BASE_URL)
            == "openai/my-custom-vllm-model"
        )
        assert (
            llms.normalize_openai_model(
                "claude-3-5-sonnet-20240620", RUNPOD_BASE_URL
            )
            == "openai/claude-3-5-sonnet-20240620"
        )

    def test_whitespace_is_stripped(self):
        assert (
            llms.normalize_openai_model(f"  {RUNPOD_MODEL}  ", RUNPOD_BASE_URL)
            == f"openai/{RUNPOD_MODEL}"
        )


class TestCreateOpenAILLM:
    def test_runpod_vllm_model_resolves_cleanly_in_litellm(self, isolated_env):
        isolated_env.env_vars = {
            "OPENAI_API_KEY": "rpa_test_key",
            "OPENAI_API_BASE": RUNPOD_BASE_URL,
        }

        llm = llms.create_llm(f"OpenAI: {RUNPOD_MODEL}", temperature=0.2)

        assert llm.model == f"openai/{RUNPOD_MODEL}"
        assert llm.base_url == RUNPOD_BASE_URL
        assert llm.api_key == "rpa_test_key"

        resolved_model, provider, _, resolved_base = litellm.get_llm_provider(
            model=llm.model,
            api_base=llm.base_url,
        )
        assert resolved_model == RUNPOD_MODEL
        assert provider == "openai"
        assert resolved_base == RUNPOD_BASE_URL

    def test_prefixed_runpod_model_is_not_double_prefixed(self, isolated_env):
        isolated_env.env_vars = {
            "OPENAI_API_KEY": "rpa_test_key",
            "OPENAI_API_BASE": RUNPOD_BASE_URL,
        }

        llm = llms.create_llm(f"OpenAI: openai/{RUNPOD_MODEL}", temperature=0.15)

        assert llm.model == f"openai/{RUNPOD_MODEL}"
        resolved_model, provider, _, _ = litellm.get_llm_provider(
            model=llm.model,
            api_base=llm.base_url,
        )
        assert resolved_model == RUNPOD_MODEL
        assert provider == "openai"

    def test_standard_openai_model_unchanged(self, isolated_env):
        isolated_env.env_vars = {
            "OPENAI_API_KEY": "sk-test-key",
            "OPENAI_API_BASE": "https://api.openai.com/v1/",
        }

        llm = llms.create_llm("OpenAI: gpt-4o-mini", temperature=0.15)

        assert llm.model == "gpt-4o-mini"
        assert llm.base_url == "https://api.openai.com/v1/"
        assert llm.api_key == "sk-test-key"

    def test_empty_openai_api_base_falls_back_to_default(self, isolated_env):
        isolated_env.env_vars = {
            "OPENAI_API_KEY": "sk-test-key",
            "OPENAI_API_BASE": "",
        }

        llm = llms.create_llm("OpenAI: gpt-4o-mini", temperature=0.15)

        assert llm.model == "gpt-4o-mini"
        assert llm.base_url == "https://api.openai.com/v1/"

    def test_missing_openai_api_key_raises(self, isolated_env):
        isolated_env.env_vars = {
            "OPENAI_API_KEY": None,
            "OPENAI_API_BASE": RUNPOD_BASE_URL,
        }

        with pytest.raises(ValueError, match="OpenAI API key not set"):
            llms.create_llm(f"OpenAI: {RUNPOD_MODEL}")

    def test_other_provider_does_not_clobber_saved_openai_env(self, isolated_env):
        isolated_env.env_vars = {
            "OPENAI_API_KEY": "rpa_test_key",
            "OPENAI_API_BASE": RUNPOD_BASE_URL,
            "OLLAMA_HOST": "http://localhost:11434",
        }

        ollama_llm = llms.create_llm("Ollama: ollama/llama3.2", temperature=0.1)
        assert ollama_llm.base_url == "http://localhost:11434"

        # Original OpenAI credentials and custom base URL must survive intact.
        assert isolated_env.env_vars["OPENAI_API_KEY"] == "rpa_test_key"
        assert isolated_env.env_vars["OPENAI_API_BASE"] == RUNPOD_BASE_URL
        assert os.environ.get("OPENAI_API_KEY") == "rpa_test_key"
        assert os.environ.get("OPENAI_API_BASE") == RUNPOD_BASE_URL

        openai_llm = llms.create_llm(f"OpenAI: {RUNPOD_MODEL}", temperature=0.2)
        assert openai_llm.model == f"openai/{RUNPOD_MODEL}"
        assert openai_llm.base_url == RUNPOD_BASE_URL
        assert openai_llm.api_key == "rpa_test_key"


class TestEnvLoadingAndOtherProviders:
    def test_load_secrets_refreshes_proxy_and_ollama_models_with_trimming(
        self, isolated_env, monkeypatch
    ):
        monkeypatch.setenv("OPENAI_API_KEY", "rpa_test_key")
        monkeypatch.setenv("OPENAI_API_BASE", f"  {RUNPOD_BASE_URL}  ")
        monkeypatch.setenv(
            "OPENAI_PROXY_MODELS",
            f" {RUNPOD_MODEL} , , meta-llama/Llama-3.1-8B-Instruct ",
        )
        monkeypatch.setenv("OLLAMA_MODELS", " ollama/llama3.2 , ollama/gemma2 ")

        with patch.object(llms, "load_dotenv"):
            llms.load_secrets_fron_env()

        assert llms.LLM_CONFIG["OpenAI"]["models"] == [
            RUNPOD_MODEL,
            "meta-llama/Llama-3.1-8B-Instruct",
        ]
        assert llms.LLM_CONFIG["Ollama"]["models"] == [
            "ollama/llama3.2",
            "ollama/gemma2",
        ]
        assert isolated_env.env_vars["OPENAI_API_BASE"] == RUNPOD_BASE_URL

        entries = llms.llm_providers_and_models()
        assert f"OpenAI: {RUNPOD_MODEL}" in entries
        assert "OpenAI: meta-llama/Llama-3.1-8B-Instruct" in entries
        assert "Ollama: ollama/llama3.2" in entries

    def test_existing_providers_remain_configured(self, isolated_env):
        for provider in ("OpenAI", "Groq", "Ollama", "Anthropic", "LM Studio", "Xai"):
            assert provider in llms.LLM_CONFIG

        isolated_env.env_vars = {
            "OPENAI_API_KEY": "sk-test",
            "OPENAI_API_BASE": "https://api.openai.com/v1/",
            "GROQ_API_KEY": "gsk-test",
            "ANTHROPIC_API_KEY": "sk-ant-test",
            "OLLAMA_HOST": "http://localhost:11434",
            "LMSTUDIO_API_BASE": "http://localhost:1234/v1",
            "XAI_API_KEY": "xai-test",
        }

        assert llms.create_llm("Groq: groq/llama3-8b-8192").model_name == "groq/llama3-8b-8192"
        assert (
            llms.create_llm("Anthropic: claude-3-5-sonnet-20240620").model
            == "claude-3-5-sonnet-20240620"
        )
        assert llms.create_llm("Ollama: ollama/llama3.2").base_url == "http://localhost:11434"
        assert llms.create_llm("Xai: xai/grok-2-1212").base_url == "https://api.x.ai/v1"
        assert llms.create_llm("LM Studio: lms-default").openai_api_base == "http://localhost:1234/v1"


class TestExportedLlmsModule:
    def test_exported_llms_handles_runpod_and_standard_models(self, monkeypatch):
        module = types.ModuleType("exported_llms_test")
        exec(compile(EXPORT_LLMS_PY, "<EXPORT_LLMS_PY>", "exec"), module.__dict__)

        monkeypatch.setenv("OPENAI_API_KEY", "rpa_test_key")
        monkeypatch.setenv("OPENAI_API_BASE", RUNPOD_BASE_URL)
        runpod_llm = module.create_llm(f"OpenAI: {RUNPOD_MODEL}", temperature=0.2)

        assert runpod_llm.model == f"openai/{RUNPOD_MODEL}"
        assert runpod_llm.base_url == RUNPOD_BASE_URL
        assert runpod_llm.api_key == "rpa_test_key"

        resolved_model, provider, _, resolved_base = litellm.get_llm_provider(
            model=runpod_llm.model,
            api_base=runpod_llm.base_url,
        )
        assert resolved_model == RUNPOD_MODEL
        assert provider == "openai"
        assert resolved_base == RUNPOD_BASE_URL

        monkeypatch.setenv("OPENAI_API_BASE", "https://api.openai.com/v1/")
        std_llm = module.create_llm("OpenAI: gpt-4o-mini", temperature=0.15)
        assert std_llm.model == "gpt-4o-mini"
        assert std_llm.base_url == "https://api.openai.com/v1/"
