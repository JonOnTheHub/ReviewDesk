from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql://reviewdesk:reviewdesk@localhost:5432/reviewdesk"
    api_key: str = Field(min_length=1)  # required, no default
    groq_api_key: str = ""
    groq_model_extract: str = ""
    groq_model_brief: str = ""
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    max_request_bytes: int = Field(default=1_048_576, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
