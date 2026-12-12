import datetime
import hashlib
import hmac
import secrets

from sqlalchemy import text

from app.database import engine


PASSWORD_ITERATIONS = 310_000
SESSION_TTL_SECONDS = 8 * 60 * 60
DUMMY_SALT = bytes(16)
DUMMY_HASH = hashlib.pbkdf2_hmac(
    "sha256", b"nonexistent-user-password", DUMMY_SALT, PASSWORD_ITERATIONS
)


def ensure_user_table(connection=None):
    statement = text(
        """
        CREATE TABLE IF NOT EXISTS dashboard_users (
            username VARCHAR(80) PRIMARY KEY,
            password_salt BYTEA NOT NULL,
            password_hash BYTEA NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            auth_version INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    if connection is not None:
        connection.execute(statement)
        return
    with engine.begin() as database_connection:
        database_connection.execute(statement)


def ensure_session_table(connection=None):
    statement = text(
        """
        CREATE TABLE IF NOT EXISTS dashboard_sessions (
            token_hash BYTEA PRIMARY KEY,
            username VARCHAR(80) NOT NULL REFERENCES dashboard_users(username) ON DELETE CASCADE,
            auth_version INTEGER NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMPTZ NOT NULL
        )
        """
    )
    if connection is not None:
        connection.execute(statement)
        connection.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS idx_dashboard_sessions_expiry
                ON dashboard_sessions (expires_at)
                """
            )
        )
        return
    with engine.begin() as database_connection:
        ensure_session_table(database_connection)


def normalize_username(username):
    value = username.strip().lower()
    if not value or len(value) > 80:
        raise ValueError("Username must contain between 1 and 80 characters.")
    return value


def password_hash(password, salt):
    if len(password) < 12 or len(password) > 1024:
        raise ValueError("Password must contain between 12 and 1024 characters.")
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)


def create_user(username, password):
    normalized = normalize_username(username)
    salt = secrets.token_bytes(16)
    derived_hash = password_hash(password, salt)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO dashboard_users (username, password_salt, password_hash)
                VALUES (:username, :salt, :password_hash)
                """
            ),
            {"username": normalized, "salt": salt, "password_hash": derived_hash},
        )
    return normalized


def reset_user_password(username, password):
    normalized = normalize_username(username)
    salt = secrets.token_bytes(16)
    derived_hash = password_hash(password, salt)
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                UPDATE dashboard_users
                SET password_salt = :salt,
                    password_hash = :password_hash,
                    auth_version = auth_version + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE username = :username
                """
            ),
            {"username": normalized, "salt": salt, "password_hash": derived_hash},
        )
        if result.rowcount == 1:
            connection.execute(
                text("DELETE FROM dashboard_sessions WHERE username = :username"),
                {"username": normalized},
            )
    return result.rowcount == 1


def set_user_active(username, active):
    normalized = normalize_username(username)
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                UPDATE dashboard_users
                SET is_active = :active,
                    auth_version = auth_version + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE username = :username
                """
            ),
            {"username": normalized, "active": active},
        )
        if result.rowcount == 1:
            connection.execute(
                text("DELETE FROM dashboard_sessions WHERE username = :username"),
                {"username": normalized},
            )
    return result.rowcount == 1


def list_users():
    with engine.connect() as connection:
        return connection.execute(
            text(
                """
                SELECT username, is_active, created_at
                FROM dashboard_users
                ORDER BY username
                """
            )
        ).mappings().all()


def authenticate_user(username, password):
    try:
        normalized = normalize_username(username)
    except (AttributeError, ValueError):
        normalized = ""

    with engine.connect() as connection:
        account = connection.execute(
            text(
                """
                SELECT username, password_salt, password_hash, is_active, auth_version
                FROM dashboard_users
                WHERE username = :username
                """
            ),
            {"username": normalized},
        ).mappings().first()

    salt = account["password_salt"] if account else DUMMY_SALT
    expected_hash = account["password_hash"] if account else DUMMY_HASH
    try:
        candidate = password_hash(password, salt)
    except (AttributeError, ValueError):
        candidate = hashlib.pbkdf2_hmac(
            "sha256", b"invalid-password", salt, PASSWORD_ITERATIONS
        )
        account = None

    if not hmac.compare_digest(candidate, expected_hash):
        return None
    if not account or not account["is_active"]:
        return None
    return {"username": account["username"], "auth_version": account["auth_version"]}


def create_session(username, auth_version):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).digest()
    expires_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
        seconds=SESSION_TTL_SECONDS
    )
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM dashboard_sessions WHERE expires_at <= CURRENT_TIMESTAMP")
        )
        connection.execute(
            text(
                """
                INSERT INTO dashboard_sessions (token_hash, username, auth_version, expires_at)
                VALUES (:token_hash, :username, :auth_version, :expires_at)
                """
            ),
            {
                "token_hash": token_hash,
                "username": username,
                "auth_version": auth_version,
                "expires_at": expires_at,
            },
        )
    return token


def active_session_user(token):
    if not isinstance(token, str) or not token or len(token) > 128:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).digest()
    with engine.connect() as connection:
        account = connection.execute(
            text(
                """
                SELECT users.username
                FROM dashboard_sessions AS sessions
                JOIN dashboard_users AS users ON users.username = sessions.username
                WHERE sessions.token_hash = :token_hash
                  AND sessions.expires_at > CURRENT_TIMESTAMP
                  AND sessions.auth_version = users.auth_version
                  AND users.is_active
                """
            ),
            {"token_hash": token_hash},
        ).first()
    return account[0] if account else None


def revoke_session(token):
    if not isinstance(token, str) or not token or len(token) > 128:
        return
    token_hash = hashlib.sha256(token.encode("utf-8")).digest()
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM dashboard_sessions WHERE token_hash = :token_hash"),
            {"token_hash": token_hash},
        )
