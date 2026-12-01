"""Autenticación por API key y roles.

Para la demo, los usuarios están en `data/users.yaml`. En un despliegue real se
sustituiría por OIDC/JWT (Entra ID, Keycloak...) manteniendo el mismo contrato:
la API solo necesita saber el rol del usuario para filtrar documentos.
"""

import hashlib
import hmac
from functools import lru_cache
from pathlib import Path

import yaml
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.config import get_settings
from app.schemas import User

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@lru_cache
def load_users(path: Path) -> tuple[list[str], dict[str, User]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    # Las claves se guardan hasheadas en memoria y se comparan en tiempo constante.
    users = {_hash(u["api_key"]): User(name=u["name"], role=u["role"]) for u in data["users"]}
    return data["roles"], users


def all_roles() -> list[str]:
    return load_users(get_settings().users_file)[0]


def get_current_user(api_key: str | None = Security(api_key_header)) -> User:
    if not api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Falta la cabecera X-API-Key")
    digest = _hash(api_key)
    for known, user in load_users(get_settings().users_file)[1].items():
        if hmac.compare_digest(known, digest):
            return user
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API key no válida")


def require_role(*roles: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requiere rol: {', '.join(roles)}")
        return user

    return checker
