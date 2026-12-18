from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    omb_db_path: str = "/data/omb_ui.db"
    omb_namespace: str = "default"
    port: int = 8000
    worker_image: str = "ghcr.io/supahcraig/omb-worker:latest"
    omb_worker_port: int = 9080

    # This install's network, passed in by `make deploy` from Terraform outputs.
    # Empty means unknown (local development, or an install not yet re-applied).
    omb_cloud: str = ""
    omb_region: str = ""
    omb_vpc_id: str = ""
    # Comma-separated ranges the control-plane pods call from.
    omb_caller_cidrs: str = ""


settings = Settings()
