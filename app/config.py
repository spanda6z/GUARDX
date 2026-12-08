from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    bot_token: str = ""
    database_url: str = ""
    wallet_encryption_key: str = ""
    privy_app_id: str = ""
    privy_app_secret: str = ""
    privy_owner_id: str = ""
    jupiter_api_key: str = ""
    solana_rpc_url: str = ""
    operator_max_buy_sol: float = 0.5
    trading_paused: bool = True


settings = Settings()
