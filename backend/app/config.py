import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings:
    # General
    APP_NAME: str = "RedTeam Plan"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # API
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000

    # Anthropic / Claude (opcional: sin clave, todo funciona en modo local)
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    CLAUDE_MODEL: str = os.getenv("CLAUDE_MODEL", "claude-opus-4-5")

    # Paths
    ARTIFACTS_DIR: Path = BASE_DIR / "artifacts"
    RESULTS_DIR: Path = BASE_DIR / "results"
    DB_PATH: str = str(BASE_DIR / "redteam_plan.db")

    # Ejecución
    TEST_TIMEOUT: int = 120

    def __init__(self):
        self.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
        self.RESULTS_DIR.mkdir(parents=True, exist_ok=True)


settings = Settings()
