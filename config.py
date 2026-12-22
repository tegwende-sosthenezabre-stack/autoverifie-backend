import os

def _load_dotenv():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        key, val = line.split("=", 1)
                        key = key.strip()
                        val = val.strip().strip("'\"")
                        if key not in os.environ:
                            os.environ[key] = val
        except Exception:
            pass

_load_dotenv()

class Config:
    """Backend Configuration for PostgreSQL and SQLite."""

    # Individual PostgreSQL Parameters (defaulting to local autoverifie_db)
    PG_HOST = os.environ.get("PG_HOST", "localhost")
    PG_PORT = os.environ.get("PG_PORT", "5432")
    PG_USER = os.environ.get("PG_USER", "postgres")
    PG_PASSWORD = os.environ.get("PG_PASSWORD", "postgres")
    PG_DATABASE = os.environ.get("PG_DATABASE", "autoverifie_db")

    # Full PostgreSQL Connection URL
    DEFAULT_PG_URL = f"postgresql://{PG_USER}:{PG_PASSWORD}@{PG_HOST}:{PG_PORT}/{PG_DATABASE}"
    DATABASE_URL = os.environ.get("DATABASE_URL", DEFAULT_PG_URL)

    # SQLite fallback database
    SQLITE_DATABASE = "autoverifie_server.db"
