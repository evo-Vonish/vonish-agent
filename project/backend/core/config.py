"""Pydantic Settings configuration for the Agent system."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _resolve_sqlite_url(url: str) -> str:
    """Resolve relative SQLite database URLs against the backend directory."""
    prefixes = ("sqlite+aiosqlite:///", "sqlite:///")
    for prefix in prefixes:
        if not url.startswith(prefix):
            continue
        db_path = url[len(prefix):]
        if not db_path or db_path == ":memory:":
            return url
        path = Path(db_path)
        if path.is_absolute():
            return url
        return f"{prefix}{(BACKEND_DIR / path).resolve().as_posix()}"
    return url


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://user:pass@localhost:5432/agent_db",
        alias="DATABASE_URL",
    )

    # Model API Keys
    deepseek_api_key: str = Field(default="", alias="DEEPSEEK_API_KEY")
    deepseek_api_base: str = Field(
        default="https://api.deepseek.com",
        alias="DEEPSEEK_API_BASE",
    )
    kimi_api_key: str = Field(default="", alias="KIMI_API_KEY")
    kimi_api_base: str = Field(
        default="https://api.moonshot.cn/v1",
        alias="KIMI_API_BASE",
    )
    glm_api_key: str = Field(default="", alias="GLM_API_KEY")
    glm_api_base: str = Field(
        default="https://open.bigmodel.cn/api/paas/v4",
        alias="GLM_API_BASE",
    )
    # Zhipu Web Search — a TEMPORARY fallback for the search tools when hollow-search-core
    # is unavailable (e.g. on the cloud server where the Node runtime is off), until the
    # self-built search engine ships. Reuses glm_api_key/glm_api_base. Engine tiers:
    # search_std (¥0.01) / search_pro (¥0.03, advanced/高阶) / search_pro_sogou|quark (¥0.05).
    zhipu_search_enabled: bool = Field(default=True, alias="ZHIPU_SEARCH_ENABLED")
    zhipu_search_engine: str = Field(default="search_pro", alias="ZHIPU_SEARCH_ENGINE")
    # Tier split: cheap 普通档 (search_std ¥0.01) for quick lookups (web_search/research_search),
    # advanced Pro档 (search_pro ¥0.03, multi-engine, fewer empty results) for deep research.
    zhipu_search_engine_std: str = Field(default="search_std", alias="ZHIPU_SEARCH_ENGINE_STD")
    zhipu_search_engine_pro: str = Field(default="search_pro", alias="ZHIPU_SEARCH_ENGINE_PRO")
    zhipu_search_content_size: str = Field(default="medium", alias="ZHIPU_SEARCH_CONTENT_SIZE")
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")

    # Official AI gateway (Vonish gateway proxy). In "official" mode the client
    # holds only a short-lived gateway token; the real provider keys live behind
    # this gateway and never reach the client. (Gateway itself is still a stub.)
    official_gateway_base: str = Field(
        default="https://api.vonish.local/v1",
        alias="OFFICIAL_GATEWAY_BASE",
    )
    official_gateway_enabled: bool = Field(default=False, alias="OFFICIAL_GATEWAY_ENABLED")
    official_gateway_token_ttl_minutes: int = Field(
        default=15, alias="OFFICIAL_GATEWAY_TOKEN_TTL_MINUTES"
    )
    # Dedicated internal signing key for app -> gateway service tokens. This is
    # deliberately separate from the browser-session encryption key.
    official_gateway_jwt_secret: str = Field(
        default="", alias="VONISH_GATEWAY_JWT_SECRET"
    )
    # Bootstrap entitlement compiled into the short-lived, server-signed
    # gateway token. These are deployment policy values, never browser input.
    # A future billing authority can replace them per user without changing the
    # gateway contract.
    official_gateway_quota_enabled: bool = Field(
        default=True, alias="OFFICIAL_GATEWAY_QUOTA_ENABLED"
    )
    official_gateway_quota_plan: str = Field(
        default="standard",
        pattern=r"^[a-z][a-z0-9_-]{0,31}$",
        alias="OFFICIAL_GATEWAY_QUOTA_PLAN",
    )
    official_gateway_quota_monthly_tokens: int = Field(
        default=2_000_000,
        ge=1,
        le=1_000_000_000_000,
        alias="OFFICIAL_GATEWAY_QUOTA_MONTHLY_TOKENS",
    )
    official_gateway_quota_rate_per_minute: int = Field(
        default=60,
        ge=1,
        le=10_000,
        alias="OFFICIAL_GATEWAY_QUOTA_RATE_PER_MINUTE",
    )
    official_gateway_quota_concurrent_requests: int = Field(
        default=4,
        ge=1,
        le=1_000,
        alias="OFFICIAL_GATEWAY_QUOTA_CONCURRENT_REQUESTS",
    )

    # Workspace
    workspace_root: str = Field(
        default="/mnt/agents/output/project/workspaces",
        alias="WORKSPACE_ROOT",
    )
    workspace_local_cache: str = Field(
        default="/mnt/agents/output/project/workspace_cache",
        alias="WORKSPACE_LOCAL_CACHE",
    )
    # Startup GC is opt-in and recoverable: UUID-like directories missing from
    # the conversation DB are moved under WORKSPACE_ROOT/.orphaned, never deleted.
    workspace_orphan_quarantine_enabled: bool = Field(
        default=False,
        alias="WORKSPACE_ORPHAN_QUARANTINE_ENABLED",
    )

    # Optional: Redis
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        alias="REDIS_URL",
    )

    # Optional TencentDB Agent Memory v3 sidecar. "shadow" performs remote
    # recall for evaluation but never injects it; "active" allows bounded,
    # untrusted remote recall into ContextBuilder. Disabled is the safe default.
    tencentdb_memory_mode: str = Field(
        default="disabled",
        alias="TENCENTDB_MEMORY_MODE",
    )
    tencentdb_memory_endpoint: str = Field(
        default="http://127.0.0.1:8420",
        alias="TENCENTDB_MEMORY_ENDPOINT",
    )
    tencentdb_memory_knowledge_endpoint: str = Field(
        default="http://127.0.0.1:8424",
        alias="TENCENTDB_MEMORY_KNOWLEDGE_ENDPOINT",
    )
    tencentdb_memory_api_key: str = Field(default="", alias="TENCENTDB_MEMORY_API_KEY")
    # Upstream Metadata/ACL endpoints require x-tdai-user-key in addition to
    # the gateway Bearer token. Keep this server-side; never expose it to Agent
    # subprocesses or response payloads.
    tencentdb_memory_control_user_key: str = Field(
        default="",
        alias="TENCENTDB_MEMORY_CONTROL_USER_KEY",
    )
    tencentdb_memory_auto_provision_users: bool = Field(
        default=False,
        alias="TENCENTDB_MEMORY_AUTO_PROVISION_USERS",
    )
    tencentdb_memory_service_id: str = Field(
        default="",
        alias="TENCENTDB_MEMORY_SERVICE_ID",
    )
    tencentdb_memory_team_id: str = Field(default="", alias="TENCENTDB_MEMORY_TEAM_ID")
    tencentdb_memory_agent_id: str = Field(default="", alias="TENCENTDB_MEMORY_AGENT_ID")
    tencentdb_memory_timeout: float = Field(
        default=2.5,
        gt=0,
        le=30,
        alias="TENCENTDB_MEMORY_TIMEOUT",
    )
    tencentdb_memory_recall_top_k: int = Field(
        default=8,
        ge=1,
        le=100,
        alias="TENCENTDB_MEMORY_RECALL_TOP_K",
    )
    tencentdb_memory_max_recall_chars: int = Field(
        default=12000,
        ge=1000,
        le=100000,
        alias="TENCENTDB_MEMORY_MAX_RECALL_CHARS",
    )
    tencentdb_memory_include_core: bool = Field(
        default=True,
        alias="TENCENTDB_MEMORY_INCLUDE_CORE",
    )
    # Remote writes are a separate opt-in because upstream v2.0.0 does not
    # cascade L0 deletion through L1/L2/L3 derived artifacts.
    tencentdb_memory_capture_enabled: bool = Field(
        default=False,
        alias="TENCENTDB_MEMORY_CAPTURE_ENABLED",
    )
    tencentdb_memory_skill_enabled: bool = Field(
        default=False,
        alias="TENCENTDB_MEMORY_SKILL_ENABLED",
    )
    tencentdb_memory_knowledge_enabled: bool = Field(
        default=False,
        alias="TENCENTDB_MEMORY_KNOWLEDGE_ENABLED",
    )
    # Writes use a transactional projection queue. It gives durable retries and
    # keeps the third-party service off the chat response path.
    tencentdb_memory_outbox_enabled: bool = Field(
        default=True,
        alias="TENCENTDB_MEMORY_OUTBOX_ENABLED",
    )
    tencentdb_memory_outbox_poll_seconds: float = Field(
        default=1.0,
        ge=0.1,
        le=60,
        alias="TENCENTDB_MEMORY_OUTBOX_POLL_SECONDS",
    )
    tencentdb_memory_outbox_batch_size: int = Field(
        default=20,
        ge=1,
        le=200,
        alias="TENCENTDB_MEMORY_OUTBOX_BATCH_SIZE",
    )
    tencentdb_memory_outbox_max_attempts: int = Field(
        default=8,
        ge=1,
        le=50,
        alias="TENCENTDB_MEMORY_OUTBOX_MAX_ATTEMPTS",
    )
    # Internal sidecars normally use plain HTTP on a private Docker network.
    # Cloud callers must opt in, and the validator only accepts loopback or a
    # single-label container DNS name in that mode.
    tencentdb_memory_allow_insecure_private: bool = Field(
        default=False,
        alias="TENCENTDB_MEMORY_ALLOW_INSECURE_PRIVATE",
    )

    # Optional: Sentry
    sentry_dsn: str = Field(default="", alias="SENTRY_DSN")

    # Logging
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Security
    secret_key: str = Field(
        default="dev-secret-key-change-in-production",
        alias="SECRET_KEY",
    )
    auth_required: bool = Field(default=False, alias="AUTH_REQUIRED")
    cloud_workspace_isolation: bool = Field(default=False, alias="CLOUD_WORKSPACE_ISOLATION")
    # SECURITY: must default False — True would neutralize the auth_required guard in
    # ToolExecutor._full_access for cloud deployments (workspace escape for all users).
    # Local desktop (auth_required=False) is unaffected either way.
    allow_cloud_full_access: bool = Field(default=False, alias="ALLOW_CLOUD_FULL_ACCESS")
    # Cloud multi-tenant deployments MUST set IS_CLOUD=true; the validator below
    # then HARD-ASSERTS the isolation invariants at startup (fail-closed) so a
    # single mis-set flag can't silently open the whole DB to cross-user reads —
    # the #1 tenancy risk flagged in the cloud research. Local desktop leaves it False.
    is_cloud: bool = Field(default=False, alias="IS_CLOUD")

    @model_validator(mode="after")
    def _enforce_cloud_isolation_invariants(self) -> "Settings":
        default_secret = "dev-secret-key-change-in-production"
        memory_mode = self.tencentdb_memory_mode.strip().lower()
        if memory_mode not in {"disabled", "shadow", "active"}:
            raise ValueError(
                "TENCENTDB_MEMORY_MODE must be one of: disabled, shadow, active"
            )
        self.tencentdb_memory_mode = memory_mode
        if memory_mode != "disabled":
            required_memory_fields = {
                "TENCENTDB_MEMORY_API_KEY": self.tencentdb_memory_api_key,
                "TENCENTDB_MEMORY_SERVICE_ID": self.tencentdb_memory_service_id,
                "TENCENTDB_MEMORY_TEAM_ID": self.tencentdb_memory_team_id,
                "TENCENTDB_MEMORY_AGENT_ID": self.tencentdb_memory_agent_id,
            }
            missing = [
                name
                for name, value in required_memory_fields.items()
                if not value.strip()
            ]
            if missing:
                raise ValueError(
                    "TencentDB memory mode requires non-empty " + ", ".join(missing)
                )
            if (
                self.tencentdb_memory_knowledge_enabled
                or self.tencentdb_memory_auto_provision_users
            ) and not self.tencentdb_memory_control_user_key.strip():
                raise ValueError(
                    "TencentDB Knowledge/auto-provision requires non-empty "
                    "TENCENTDB_MEMORY_CONTROL_USER_KEY"
                )
            from urllib.parse import urlparse

            endpoints = {
                "TENCENTDB_MEMORY_ENDPOINT": self.tencentdb_memory_endpoint,
            }
            if self.tencentdb_memory_knowledge_enabled:
                endpoints["TENCENTDB_MEMORY_KNOWLEDGE_ENDPOINT"] = (
                    self.tencentdb_memory_knowledge_endpoint
                )
            for name, value in endpoints.items():
                parsed_memory_url = urlparse(value)
                if (
                    parsed_memory_url.scheme not in {"http", "https"}
                    or not parsed_memory_url.hostname
                ):
                    raise ValueError(f"{name} must be an absolute HTTP(S) URL")
                if self.is_cloud and parsed_memory_url.scheme != "https":
                    hostname = parsed_memory_url.hostname.lower()
                    private_name = (
                        hostname in {"127.0.0.1", "localhost", "::1"}
                        or "." not in hostname
                    )
                    if not (
                        self.tencentdb_memory_allow_insecure_private and private_name
                    ):
                        raise ValueError(
                            f"IS_CLOUD=true requires HTTPS {name}, unless "
                            "TENCENTDB_MEMORY_ALLOW_INSECURE_PRIVATE=true and the "
                            "endpoint is loopback/private container DNS"
                        )
        if self.is_cloud:
            if not self.auth_required:
                raise ValueError(
                    "IS_CLOUD=true requires AUTH_REQUIRED=true — refusing to boot a "
                    "multi-tenant cloud build with authentication disabled."
                )
            if self.allow_cloud_full_access:
                raise ValueError(
                    "IS_CLOUD=true forbids ALLOW_CLOUD_FULL_ACCESS=true — it neutralizes "
                    "per-user workspace isolation. Refusing to boot."
                )
            if self.secret_key == default_secret:
                raise ValueError(
                    "IS_CLOUD=true forbids the default SECRET_KEY — refusing to boot "
                    "with a publicly known signing secret."
                )
            if not self.account_oidc_issuer or not self.account_oidc_client_id:
                raise ValueError(
                    "IS_CLOUD=true requires an external OIDC provider — set "
                    "ACCOUNT_OIDC_ISSUER and ACCOUNT_OIDC_CLIENT_ID."
                )
            if self.official_gateway_enabled and not self.official_gateway_jwt_secret:
                raise ValueError(
                    "IS_CLOUD=true with OFFICIAL_GATEWAY_ENABLED=true requires "
                    "VONISH_GATEWAY_JWT_SECRET."
                )
        elif self.auth_required and self.secret_key == default_secret:
            raise ValueError(
                "AUTH_REQUIRED=true forbids the default SECRET_KEY — set a strong "
                "SECRET_KEY before enabling authentication."
            )
        return self

    # External identity provider. Local development has no account database and
    # simply runs with AUTH_REQUIRED=false. Cloud deployments configure a standard
    # OpenID Connect issuer (currently ZITADEL).
    account_oidc_issuer: str = Field(default="", alias="ACCOUNT_OIDC_ISSUER")
    account_oidc_client_id: str = Field(default="", alias="ACCOUNT_OIDC_CLIENT_ID")
    account_oidc_audience: str = Field(default="", alias="ACCOUNT_OIDC_AUDIENCE")
    account_oidc_redirect_uri: str = Field(default="", alias="ACCOUNT_OIDC_REDIRECT_URI")
    account_oidc_scopes: str = Field(
        default="openid profile email offline_access", alias="ACCOUNT_OIDC_SCOPES"
    )
    account_oidc_audience_scope: str = Field(default="", alias="ACCOUNT_OIDC_AUDIENCE_SCOPE")
    account_oidc_api_client_id: str = Field(default="", alias="ACCOUNT_OIDC_API_CLIENT_ID")
    account_oidc_api_client_secret: str = Field(
        default="", alias="ACCOUNT_OIDC_API_CLIENT_SECRET"
    )
    account_oidc_introspection_cache_seconds: int = Field(
        default=15, alias="ACCOUNT_OIDC_INTROSPECTION_CACHE_SECONDS"
    )
    account_website_url: str = Field(default="", alias="ACCOUNT_WEBSITE_URL")
    account_registration_url: str = Field(default="", alias="ACCOUNT_REGISTRATION_URL")
    # Immutable OIDC subjects allowed to access the Vonish administration APIs.
    # Comma- or whitespace-separated; usernames and email addresses are never
    # treated as authorization claims because both may change or be reused.
    account_admin_subjects: str = Field(default="", alias="ACCOUNT_ADMIN_SUBJECTS")

    # Server
    host: str = Field(default="127.0.0.1", alias="HOST")
    port: int = Field(default=18480, alias="PORT")
    reload: bool = Field(default=False, alias="RELOAD")

    # Agent Runtime V2 rollout controls. Each seam is independently reversible
    # so a projection, pipeline hook, or shadow experiment cannot force a full
    # runtime rollback. Shadow compaction never mutates the provider request.
    runtime_v2_enabled: bool = Field(default=True, alias="RUNTIME_V2_ENABLED")
    runtime_v2_projection_reads_enabled: bool = Field(
        default=True,
        alias="RUNTIME_V2_PROJECTION_READS_ENABLED",
    )
    runtime_v2_normalized_results_enabled: bool = Field(
        default=True,
        alias="RUNTIME_V2_NORMALIZED_RESULTS_ENABLED",
    )
    tool_pipeline_enabled: bool = Field(default=True, alias="TOOL_PIPELINE_ENABLED")
    compaction_shadow_enabled: bool = Field(
        default=True,
        alias="COMPACTION_SHADOW_ENABLED",
    )

    # Research Core runtime
    hollow_search_core_enabled: bool = Field(
        default=True,
        alias="HOLLOW_SEARCH_CORE_ENABLED",
    )
    hollow_search_core_url: str = Field(
        default="http://127.0.0.1:3000",
        alias="HOLLOW_SEARCH_CORE_URL",
    )
    hollow_search_core_timeout: float = Field(
        default=120.0,
        alias="HOLLOW_SEARCH_CORE_TIMEOUT",
    )
    hollow_search_core_auto_start: bool = Field(
        default=True,
        alias="HOLLOW_SEARCH_CORE_AUTO_START",
    )
    hollow_search_core_path: str = Field(
        default=str(BACKEND_DIR / "tool_runtimes" / "hollow_search_core"),
        alias="HOLLOW_SEARCH_CORE_PATH",
    )

    # Browser automation runtime
    browser_runtime_enabled: bool = Field(
        default=True,
        alias="BROWSER_RUNTIME_ENABLED",
    )
    browser_runtime_url: str = Field(
        default="http://127.0.0.1:18482",
        alias="BROWSER_RUNTIME_URL",
    )
    browser_runtime_timeout: float = Field(
        default=120.0,
        alias="BROWSER_RUNTIME_TIMEOUT",
    )
    browser_runtime_auto_start: bool = Field(
        default=True,
        alias="BROWSER_RUNTIME_AUTO_START",
    )
    browser_runtime_path: str = Field(
        default=str(BACKEND_DIR / "tool_runtimes" / "browser_runtime"),
        alias="BROWSER_RUNTIME_PATH",
    )
    browser_runtime_headless: bool = Field(
        default=True,
        alias="BROWSER_RUNTIME_HEADLESS",
    )
    browser_runtime_executable_path: str = Field(
        default="",
        alias="BROWSER_EXECUTABLE_PATH",
    )

    # Scrapling web scraping (web_scrape tool + in-app reader view).
    # HTTP tier (curl_cffi) needs no browser; render/stealth tiers need browsers
    # provisioned via `scrapling install`. scrapling_render_backend selects how a
    # JS page renders when render=True: "browser_runtime" reuses VonishAgent's own
    # browser runtime (no 2nd Chromium) and falls back to Scrapling's DynamicFetcher;
    # "scrapling" uses DynamicFetcher directly.
    scrapling_enabled: bool = Field(default=True, alias="SCRAPLING_ENABLED")
    scrapling_solve_cloudflare: bool = Field(default=False, alias="SCRAPLING_SOLVE_CLOUDFLARE")
    scrapling_render_backend: str = Field(default="browser_runtime", alias="SCRAPLING_RENDER_BACKEND")
    scrapling_timeout: int = Field(default=45, alias="SCRAPLING_TIMEOUT")

    # Visual Asset Engine (图片供应链) — external provider API keys.
    # Empty by default: the engine is local-first and runs with zero keys via
    # LocalAssetProvider. Each external provider only activates when its key
    # is set (see visual_asset/providers.available_providers).
    visual_asset_pexels_key: str = Field(default="", alias="VISUAL_ASSET_PEXELS_KEY")
    visual_asset_pixabay_key: str = Field(default="", alias="VISUAL_ASSET_PIXABAY_KEY")
    visual_asset_openverse_key: str = Field(default="", alias="VISUAL_ASSET_OPENVERSE_KEY")

    # Multimodal image ingestion (云端多模态图片接入).
    # Controls the lifecycle of full image content-blocks in the model context.
    # Defaults are conservative: a photo stays "live" (sent as a real image to
    # the model) for only the most recent IMAGE_CONTEXT_ROUNDS assistant turns,
    # and never more than IMAGE_CONTEXT_MAX_LIVE images at once. Older / excess
    # images degrade to a text caption + content reference so they never blow up
    # the token budget. These only affect vision-capable models; for non-vision
    # models images always degrade to text regardless of these values.
    image_context_rounds: int = Field(default=2, alias="IMAGE_CONTEXT_ROUNDS")
    image_context_max_live: int = Field(default=3, alias="IMAGE_CONTEXT_MAX_LIVE")
    # Single-image protection: images whose longest edge exceeds this are
    # downscaled (preserving aspect ratio) before base64 encoding, to avoid
    # exploding the token count of a single request.
    image_max_edge_px: int = Field(default=1568, alias="IMAGE_MAX_EDGE_PX")
    # Hard cap on encoded image bytes that may be sent for a single image. If an
    # image is still larger than this after downscaling, it degrades to text.
    image_max_bytes: int = Field(default=5_000_000, alias="IMAGE_MAX_BYTES")

    @property
    def async_database_url(self) -> str:
        """Ensure async driver is used."""
        url = _resolve_sqlite_url(self.database_url)
        if url.startswith("sqlite:///"):
            url = url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
        if url.startswith("postgresql://") and "asyncpg" not in url:
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def sync_database_url(self) -> str:
        """Get sync database URL for Alembic."""
        url = _resolve_sqlite_url(self.database_url)
        if url.startswith("sqlite+aiosqlite:///"):
            url = url.replace("sqlite+aiosqlite:///", "sqlite:///", 1)
        if "asyncpg" in url:
            url = url.replace("postgresql+asyncpg://", "postgresql://", 1)
        return url


# Global settings instance
settings = Settings()


# ---------------------------------------------------------------------------
# Model Configurations (SPEC.md Section 8)
# ---------------------------------------------------------------------------

class ModelConfig(BaseModel):
    """Configuration for a specific model."""

    provider: str
    context_window: int
    max_output_tokens: int
    supports_vision: bool
    supports_json_mode: bool
    supports_thinking: bool
    supports_context_cache: bool
    default_thinking_effort: str = "max"


# Going forward we keep exactly three models: deepseek-v4-pro, kimi-k3, and
# glm-5.2. All are thinking-locked to max effort.
DEFAULT_HELPER_MODEL_ID = "deepseek-v4-pro"

LEGACY_MODEL_ALIASES: dict[str, str] = {
    "kimi-k2-7": "kimi-k3",
    "kimi-k2.7-code": "kimi-k3",
}


def canonical_model_id(model_id: str) -> str:
    """Normalize retired model identifiers without exposing them in /models."""
    normalized = str(model_id or "").strip()
    return LEGACY_MODEL_ALIASES.get(normalized, normalized)

MODEL_CONFIGS: dict[str, ModelConfig] = {
    "deepseek-v4-pro": ModelConfig(
        provider="deepseek",
        context_window=256_000,
        max_output_tokens=8192,
        supports_vision=False,
        supports_json_mode=True,
        supports_thinking=True,
        supports_context_cache=True,
        default_thinking_effort="max",
    ),
    "kimi-k3": ModelConfig(
        provider="kimi",
        context_window=1_048_576,
        max_output_tokens=8192,
        supports_vision=True,
        supports_json_mode=True,
        supports_thinking=True,
        supports_context_cache=True,
        default_thinking_effort="max",
    ),
    # GLM / Zhipu AI
    "glm-5.2": ModelConfig(
        provider="glm",
        context_window=1_000_000,
        max_output_tokens=128_000,
        supports_vision=True,
        supports_json_mode=True,
        supports_thinking=True,
        supports_context_cache=True,
        default_thinking_effort="max",
    ),
}


# ---------------------------------------------------------------------------
# Context Profile Configurations (SPEC.md Section 7)
# ---------------------------------------------------------------------------

class ContextProfile(BaseModel):
    """Context profile defining resource allocation strategy."""

    max_input_tokens: int
    recent_turns: int
    tool_result_mode: str  # "summary" | "hybrid" | "verbose"
    multimodal_mode: str  # "caption_only" | "caption_plus_refs" | "rich"
    memory_recall_top_k: int
    compression_strategy: str  # "aggressive" | "balanced" | "minimal"


CONTEXT_PROFILES: dict[str, ContextProfile] = {
    "cheap": ContextProfile(
        max_input_tokens=256000,
        recent_turns=5,
        tool_result_mode="hybrid",
        multimodal_mode="caption_only",
        memory_recall_top_k=5,
        compression_strategy="minimal",
    ),
    "balanced": ContextProfile(
        max_input_tokens=256000,
        recent_turns=5,
        tool_result_mode="hybrid",
        multimodal_mode="caption_plus_refs",
        memory_recall_top_k=12,
        compression_strategy="minimal",
    ),
    "max": ContextProfile(
        max_input_tokens=256000,
        recent_turns=5,
        tool_result_mode="hybrid",
        multimodal_mode="rich",
        memory_recall_top_k=30,
        compression_strategy="minimal",
    ),
    "custom": ContextProfile(
        max_input_tokens=256000,
        recent_turns=5,
        tool_result_mode="hybrid",
        multimodal_mode="caption_plus_refs",
        memory_recall_top_k=12,
        compression_strategy="minimal",
    ),
}


def get_model_config(model_id: str) -> ModelConfig:
    """Get model configuration by model ID."""
    if model_id not in MODEL_CONFIGS:
        raise ValueError(f"Unknown model: {model_id}")
    return MODEL_CONFIGS[model_id]


def get_context_profile(name: str) -> ContextProfile:
    """Get context profile by name."""
    if name not in CONTEXT_PROFILES:
        raise ValueError(f"Unknown context profile: {name}")
    return CONTEXT_PROFILES[name]
