"""Configuração tipada da aplicação (pydantic-settings).

Cobre todas as variáveis de ambiente da seção 5 do PRD.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configurações da aplicação carregadas do ambiente / arquivo .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: Literal["production", "development", "test"] = "production"
    log_level: str = "INFO"
    api_keys: str = ""
    require_api_key: bool = True
    cors_origins: str = ""
    max_upload_bytes: int = 10_485_760
    max_image_pixels: int = 40_000_000
    default_ocr_lang: str = "por+eng"
    ocr_timeout_seconds: int = 30
    rate_limit_per_minute: int = 60
    tesseract_cmd: str = "/usr/bin/tesseract"

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        return value.upper()

    @property
    def api_keys_list(self) -> list[str]:
        """Lista de API keys configuradas (separadas por vírgula)."""
        return [key.strip() for key in self.api_keys.split(",") if key.strip()]

    @property
    def cors_origins_list(self) -> list[str]:
        """Lista de origens CORS permitidas (separadas por vírgula)."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Retorna a instância singleton de Settings (cacheada via lru_cache)."""
    return Settings()
