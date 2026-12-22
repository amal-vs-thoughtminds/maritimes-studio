from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://studio:studio_local_pw@localhost:5433/maritime_studio"
    cors_origins: str = "http://localhost:3000"
    # Encrypts provider keys and tool secrets at rest. When empty, a random secret is
    # generated once and kept in `secret_file` (mount a volume there to persist it).
    app_secret: str = ""
    secret_file: str = "./.studio_secret"
    seed_reference_data: bool = True  # ports, fleet, berths, tariffs...
    seed_workspace: bool = True  # starter agents, knowledge bases, run history
    allow_private_tool_hosts: bool = False  # let HTTP tools reach private/LAN addresses
    max_tool_rounds: int = 8
    llm_timeout_s: int = 120


settings = Settings()
