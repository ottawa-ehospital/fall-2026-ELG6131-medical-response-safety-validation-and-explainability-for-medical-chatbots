import os
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
import jwt

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "SUPER_SECRET_KEY_EHEALTH_PROJECT")
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(
        plain_password.encode("utf-8"), hashed_password.encode("utf-8")
    )


def hash_security_answer(answer: str) -> str:
    cleaned = answer.strip().lower()
    return hash_password(cleaned)


def verify_security_answer(plain_answer: str, hashed_answer: str) -> bool:
    cleaned = plain_answer.strip().lower()
    return verify_password(cleaned, hashed_answer)


def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(hours=8)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_login_session_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=5)
    to_encode.update({"exp": expire, "scope": "2fa_pending"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None