import hashlib
import json
import secrets
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from .connection import get_connection

_auth_initialized = False
_auth_init_lock = threading.Lock()

_SESSION_CACHE: Dict[str, tuple] = {}
_SESSION_CACHE_LOCK = threading.Lock()
_SESSION_CACHE_TTL = 30.0  # seconds


def invalidate_session_cache(raw_token: Optional[str] = None) -> None:
    """Clear cached session entries for a specific token or all users."""
    with _SESSION_CACHE_LOCK:
        if raw_token:
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            _SESSION_CACHE.pop(token_hash, None)
        else:
            _SESSION_CACHE.clear()


def init_auth_system():
    """Ensure dashboard_auth and dashboard_session tables are configured with default admin."""
    global _auth_initialized
    if _auth_initialized:
        return
    with _auth_init_lock:
        if _auth_initialized:
            return
        with get_connection() as conn, conn.cursor() as cur:
            # 1. Ensure dashboard_auth exists
            cur.execute("""
                CREATE TABLE IF NOT EXISTS dashboard_auth (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    username VARCHAR(50) DEFAULT 'admin',
                    phone VARCHAR(30) DEFAULT NULL,
                    password_salt VARCHAR(64) NOT NULL,
                    password_hash VARCHAR(128) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """)

            # Check if username column exists
            cur.execute("""
                SELECT COUNT(*) as cnt 
                FROM information_schema.COLUMNS 
                WHERE TABLE_SCHEMA = DATABASE() 
                  AND TABLE_NAME = 'dashboard_auth' 
                  AND COLUMN_NAME = 'username';
            """)
            if cur.fetchone()["cnt"] == 0:
                cur.execute("ALTER TABLE dashboard_auth ADD COLUMN username VARCHAR(50) DEFAULT 'admin' AFTER id, ADD UNIQUE INDEX idx_username (username);")

            # Check if role column exists
            cur.execute("""
                SELECT COUNT(*) as cnt 
                FROM information_schema.COLUMNS 
                WHERE TABLE_SCHEMA = DATABASE() 
                  AND TABLE_NAME = 'dashboard_auth' 
                  AND COLUMN_NAME = 'role';
            """)
            if cur.fetchone()["cnt"] == 0:
                cur.execute("ALTER TABLE dashboard_auth ADD COLUMN role VARCHAR(30) DEFAULT 'Admin' AFTER phone;")

            # Check if created_at column exists
            cur.execute("""
                SELECT COUNT(*) as cnt 
                FROM information_schema.COLUMNS 
                WHERE TABLE_SCHEMA = DATABASE() 
                  AND TABLE_NAME = 'dashboard_auth' 
                  AND COLUMN_NAME = 'created_at';
            """)
            if cur.fetchone()["cnt"] == 0:
                cur.execute("ALTER TABLE dashboard_auth ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;")

            # Check if allowed_menus column exists
            cur.execute("""
                SELECT COUNT(*) as cnt 
                FROM information_schema.COLUMNS 
                WHERE TABLE_SCHEMA = DATABASE() 
                  AND TABLE_NAME = 'dashboard_auth' 
                  AND COLUMN_NAME = 'allowed_menus';
            """)
            if cur.fetchone()["cnt"] == 0:
                cur.execute("ALTER TABLE dashboard_auth ADD COLUMN allowed_menus TEXT DEFAULT '*' AFTER role;")

            cur.execute("""
                SELECT COUNT(*) as cnt FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'dashboard_auth'
                  AND COLUMN_NAME = 'otp_secret';
            """)
            if cur.fetchone()["cnt"] == 0:
                cur.execute("ALTER TABLE dashboard_auth ADD COLUMN otp_secret VARCHAR(64) DEFAULT NULL;")

            # 2. Ensure dashboard_session exists
            cur.execute("""
                CREATE TABLE IF NOT EXISTS dashboard_session (
                    token_hash VARCHAR(128) PRIMARY KEY,
                    user_id INT DEFAULT 1,
                    expires_at DATETIME NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS dashboard_audit_log (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NULL,
                    action VARCHAR(80) NOT NULL,
                    details VARCHAR(255) DEFAULT NULL,
                    ip_address VARCHAR(64) DEFAULT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_audit_created_at (created_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS dashboard_ai_chat (
                    id BIGINT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NOT NULL,
                    action_type ENUM('chat','insights','forecast') NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_ai_chat_user_created (user_id, created_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
            """)

            # 3. Seed or ensure admin user exists
            cur.execute("SELECT * FROM dashboard_auth WHERE username = 'admin' OR phone = 'admin'")
            admin_user = cur.fetchone()

            if not admin_user:
                salt = secrets.token_hex(16)
                pwd_hash = hashlib.sha256((salt + "admin").encode("utf-8")).hexdigest()
                cur.execute("""
                    INSERT INTO dashboard_auth (username, phone, password_salt, password_hash)
                    VALUES ('admin', '01795469462', %s, %s)
                """, (salt, pwd_hash))
            conn.commit()
    _auth_initialized = True

def authenticate_user(username_or_phone: str, password: str, otp: str = "") -> Optional[Dict[str, Any]]:
    """Authenticate user against dashboard_auth."""
    init_auth_system()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT * FROM dashboard_auth 
                WHERE username = %s OR phone = %s
                LIMIT 1
            """, (username_or_phone, username_or_phone))
            user = cur.fetchone()
            if not user:
                return None

            salt = user.get("password_salt") or ""
            expected_hash = user.get("password_hash") or ""
            calculated_hash = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()

            if calculated_hash == expected_hash:
                if user.get("otp_secret"):
                    try:
                        import pyotp
                        if not otp or not pyotp.TOTP(user["otp_secret"]).verify(otp):
                            return None
                    except ImportError:
                        return None
                return {
                    "id": user["id"],
                    "username": user.get("username", "admin"),
                    "phone": user.get("phone", ""),
                }
            return None


def audit_event(user_id: Optional[int], action: str, details: str = "", ip_address: str = "") -> None:
    """Write an audit record without changing business data."""
    init_auth_system()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO dashboard_audit_log (user_id, action, details, ip_address) VALUES (%s, %s, %s, %s)",
                (user_id, action[:80], details[:255], ip_address[:64]),
            )
            conn.commit()

def create_session(user_id: int, days: int = 7) -> str:
    """Create a new session token and store hash in database."""
    init_auth_system()
    raw_token = secrets.token_hex(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = datetime.now() + timedelta(days=days)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO dashboard_session (token_hash, user_id, expires_at)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE expires_at = VALUES(expires_at)
            """, (token_hash, user_id, expires_at))
            conn.commit()
            return raw_token

def verify_session(raw_token: str) -> bool:
    """Verify session token validity."""
    if not raw_token:
        return False
    return get_session_user(raw_token) is not None

def destroy_session(raw_token: str) -> bool:
    """Delete session upon logout."""
    if not raw_token:
        return True
    invalidate_session_cache(raw_token)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM dashboard_session WHERE token_hash = %s", (token_hash,))
            conn.commit()
            return True

def get_session_user(raw_token: str) -> Optional[Dict[str, Any]]:
    """Get authenticated user info for session with in-memory TTL caching."""
    if not raw_token:
        return None
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = time.time()

    with _SESSION_CACHE_LOCK:
        if token_hash in _SESSION_CACHE:
            user_data, expires = _SESSION_CACHE[token_hash]
            if now < expires:
                return user_data.copy()
            else:
                del _SESSION_CACHE[token_hash]

    init_auth_system()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT u.id, u.username, u.phone, u.role, u.allowed_menus
                FROM dashboard_session s
                JOIN dashboard_auth u ON s.user_id = u.id
                WHERE s.token_hash = %s AND s.expires_at > NOW()
                LIMIT 1
            """, (token_hash,))
            user = cur.fetchone()
            if not user:
                return None
            raw_menus = user.get("allowed_menus")
            if not raw_menus or raw_menus == "*":
                user["allowed_menus"] = "*"
            else:
                try:
                    user["allowed_menus"] = json.loads(raw_menus)
                except Exception:
                    user["allowed_menus"] = [int(x.strip()) for x in str(raw_menus).split(",") if x.strip().isdigit()]
            with _SESSION_CACHE_LOCK:
                if len(_SESSION_CACHE) > 500:
                    _SESSION_CACHE.clear()
                _SESSION_CACHE[token_hash] = (user, now + _SESSION_CACHE_TTL)
            return user.copy()


def save_ai_chat(user_id: int, action_type: str, question: str, answer: str) -> int:
    """Persist one AI interaction for later retrieval by the user."""
    init_auth_system()
    if action_type not in ("chat", "insights", "forecast"):
        action_type = "chat"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO dashboard_ai_chat (user_id, action_type, question, answer)
                VALUES (%s, %s, %s, %s)
                """,
                (int(user_id), action_type, str(question)[:2000], str(answer)),
            )
            conn.commit()
            cur.execute("SELECT LAST_INSERT_ID() as id")
            row = cur.fetchone()
            return int(row["id"]) if row else 0


def get_ai_chat_history(user_id: int, action_type: str = None, keyword: str = None,
                        from_date: str = None, to_date: str = None, limit: int = 50):
    """Retrieve previous AI chats for a user, optionally filtered."""
    init_auth_system()
    if limit > 200:
        limit = 200
    sql = """
        SELECT id, action_type, question, answer, created_at
        FROM dashboard_ai_chat
        WHERE user_id = %s
    """
    params = [int(user_id)]
    if action_type in ("chat", "insights", "forecast"):
        sql += " AND action_type = %s"
        params.append(action_type)
    if keyword:
        sql += " AND (question LIKE %s OR answer LIKE %s)"
        like = "%" + str(keyword) + "%"
        params.extend([like, like])
    if from_date:
        sql += " AND created_at >= %s"
        params.append(from_date)
    if to_date:
        sql += " AND created_at <= %s"
        params.append(to_date)
    sql += " ORDER BY created_at DESC LIMIT %s"
    params.append(int(limit))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
    return rows
