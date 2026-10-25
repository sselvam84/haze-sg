from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    nea_api_key: str = ""
    nasa_firms_api_key: str = ""
    openmeteo_api_url: str = "https://api.open-meteo.com/v1/forecast"
    database_url: str = ""
    redis_url: str = "redis://localhost:6379/0"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    debug: bool = True
    model_retrain_interval_hours: int = 1
    forecast_horizon_hours: int = 72
    training_window_days: int = 365

    class Config:
        env_file = ".env"


settings = Settings()
