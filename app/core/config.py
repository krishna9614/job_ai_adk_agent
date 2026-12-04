from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = Field(..., alias="DATABASE_URL")

    # Supabase Auth uses the public anon key only.
    supabase_url: str | None = Field(None, alias="SUPABASE_URL")
    supabase_anon_key: str | None = Field(None, alias="SUPABASE_ANON_KEY")
    # Supabase Storage: the service-role key stays on the server; it is never returned or logged.
    supabase_service_role_key: SecretStr | None = Field(None, alias="SUPABASE_SERVICE_ROLE_KEY")
    profile_photos_bucket: str = Field("profile-photos", alias="PROFILE_PHOTOS_BUCKET")
    resumes_bucket: str = Field("resumes", alias="RESUMES_BUCKET")

    # Frontend origin; password-reset emails redirect to {FRONTEND_URL}/reset-password.
    frontend_url: str | None = Field(None, alias="FRONTEND_URL")
    # Encrypts the 15-minute password-recovery tickets (any long random string).
    recovery_token_secret: str | None = Field(None, alias="RECOVERY_TOKEN_SECRET")

    api_host: str = Field("127.0.0.1", alias="API_HOST")
    api_port: int = Field(8000, alias="API_PORT")


@lru_cache
def get_settings() -> Settings:
    return Settings()
