"""Ortam değişkenlerinden (.env) okunan altyapı ayarları.

Burada yalnızca sunucuya özgü bilgiler (veritabanı adresi, anahtarlar, dosya yolları) bulunur.
Kullanıcının değiştirebileceği her ayar (stil, kurgu, bütçe vb.) veritabanında tutulur.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sefo:sefo@localhost:5432/sefo"
    public_url: str = "http://localhost:3000"
    defaults_file: Path = Path(__file__).resolve().parents[2] / "config" / "defaults.yaml"
    data_dir: Path = Path("/data")

    anthropic_api_key: str | None = None
    pexels_api_key: str | None = None
    pixabay_api_key: str | None = None
    runway_api_key: str | None = None
    runway_base_url: str = "https://api.dev.runwayml.com"
    google_service_account_file: Path | None = None
    # TikTok geliştirici uygulaması (Yayın Merkezi → TikTok taslak gönderimi). anahtar-ekle.sh ile eklenir.
    tiktok_client_key: str | None = None
    tiktok_client_secret: str | None = None
    # Sunucudaki ücretsiz yerel yapay zekâ (Ollama). Docker içinde servis adıyla erişilir, dışarıya açık değildir.
    ollama_url: str = "http://ollama:11434"

    # Erişim çerezinin yalnızca HTTPS üzerinden gönderilmesi (sunucuda açık, yerel geliştirmede kapalı).
    cookie_secure: bool = True


@lru_cache
def env() -> Env:
    return Env()
