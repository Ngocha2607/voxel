from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_name: str = "Voxel"
    version: str = "1.0.0"
    api_prefix: str = "/api/v1"
    debug: bool = False
    postgres_user: str
    postgres_password: str 
    postgres_db: str
    postgres_port: int = 5433   
    postgres_host: str       
    @property
    def postgres_url(self) -> str:
        return f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

@lru_cache
def get_settings() -> Settings: 
    return Settings()