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

    # What this image is: built into it (Dockerfile, last stage), never set by the chart.
    # A release ("0.1.0"), a commit after one ("0.1.0+689fbf7"), a build of your own
    # ("0.1.0+689fbf7.local", ".dirty"), or "dev" for anything else.
    omb_build_version: str = "dev"
    omb_build_commit: str = ""
    omb_build_time: str = ""   # UTC, ISO 8601


settings = Settings()
