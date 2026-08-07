"""Application settings, loaded from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SQLite by default so the project runs with no external services.
    # Point at PostgreSQL in deployment, e.g.
    #   postgresql+psycopg://user:pass@localhost:5432/appointments
    database_url: str = "sqlite:///./appointments.db"

    # RFC 7518 §3.2 requires an HMAC key at least as long as the hash output —
    # 32 bytes for SHA-256. The default is a clearly-labelled development value
    # and is rejected by `assert_production_ready()`.
    jwt_secret: str = "dev-only-insecure-secret-do-not-use-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # A booking may not be cancelled inside this window before it starts.
    cancellation_window_minutes: int = 60

    # Maximum page size a client may request on list endpoints.
    max_page_size: int = 100

    # bcrypt work factor. The library default (12) is right for production;
    # tests lower it so a suite that hashes dozens of passwords stays fast.
    bcrypt_rounds: int = 12


MIN_JWT_SECRET_BYTES = 32
DEV_JWT_SECRET = "dev-only-insecure-secret-do-not-use-in-production"


class InsecureConfigurationError(RuntimeError):
    pass


settings = Settings()


def assert_production_ready(s: Settings | None = None) -> None:
    """Fail loudly if the app is about to run with development credentials.

    Called at startup rather than at import so tests can use a short-lived
    secret without tripping it.
    """
    s = s or settings
    if s.jwt_secret == DEV_JWT_SECRET:
        raise InsecureConfigurationError(
            "JWT_SECRET is still the built-in development value; set a real one"
        )
    if len(s.jwt_secret.encode("utf-8")) < MIN_JWT_SECRET_BYTES:
        raise InsecureConfigurationError(
            f"JWT_SECRET must be at least {MIN_JWT_SECRET_BYTES} bytes "
            f"(RFC 7518 section 3.2); got {len(s.jwt_secret.encode('utf-8'))}"
        )
