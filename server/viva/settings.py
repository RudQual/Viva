"""Everything that is different between your computer and a real server. Read from the environment or `.env`."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VIVA_", env_file=".env", extra="ignore")

    database_url: str = ""
    website: str = "http://localhost:5180"  # only this website may send requests with a login
    secure_cookies: bool = True

    # Any provider with an OpenAI-style API
    model_url: str = ""
    model_name: str = ""
    model_key: str = ""

    meaning_folder: str = ""  # model.onnx and tokenizer.json. Empty: search by words only

    calls_per_day: int = 300  # for each person, so that nobody can use up the budget
    projects_per_person: int = 10


@lru_cache
def settings() -> Settings:
    return Settings()
