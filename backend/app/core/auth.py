from fastapi import Request, HTTPException, Depends, WebSocket, WebSocketDisconnect
from firebase_admin import auth, credentials, initialize_app

from backend.app.core.logging_utils import get_logger
from backend.app.core.settings import settings

logger = get_logger("arcagent.auth")

# Initialize Firebase app only once
try:
    if settings.firebase_service_account_json and settings.firebase_service_account_json.exists():
        cred = credentials.Certificate(str(settings.firebase_service_account_json))
        initialize_app(cred)
    elif settings.firebase_project_id:
        initialize_app(options={'projectId': settings.firebase_project_id})
    else:
        # Fallback for completely local testing without Firebase config
        initialize_app()
except ValueError:
    pass # Already initialized

if not settings.allowed_emails and not settings.allowed_email_domains:
    logger.warning(
        "ALLOWED_EMAILS / ALLOWED_EMAIL_DOMAINS are both empty: ANY Google account "
        "can sign in and use the API. Set one of them before exposing this publicly."
    )


def is_email_allowed(email: str | None, email_verified: bool) -> bool:
    """Firebase proves who the caller is; this decides whether that person
    may use ArcAgent at all. With no allowlist configured, everyone is let in
    (local dev) — see the startup warning above."""
    if not settings.allowed_emails and not settings.allowed_email_domains:
        return True
    if not email or not email_verified:
        return False
    email = email.strip().lower()
    if email in settings.allowed_emails:
        return True
    return email.rsplit("@", 1)[-1] in settings.allowed_email_domains


def _authorize(decoded_token: dict) -> dict:
    if not is_email_allowed(decoded_token.get("email"), bool(decoded_token.get("email_verified"))):
        logger.warning("Rejected sign-in from non-allowlisted account: %s", decoded_token.get("email"))
        raise HTTPException(status_code=403, detail="This account is not allowed to use ArcAgent")
    return decoded_token


def verify_firebase_token(request: Request):
    auth_header = request.headers.get("Authorization")

    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")

    id_token = auth_header.split(" ")[1]

    try:
        decoded_token = auth.verify_id_token(id_token, clock_skew_seconds=60)
    except Exception as e:
        logger.info("Token verification failed: %s", e)
        raise HTTPException(status_code=401, detail="Invalid token")
    return _authorize(decoded_token)

async def get_current_user(token: dict = Depends(verify_firebase_token)):
    return token


async def get_current_user_ws(websocket: WebSocket) -> dict:
    """WebSocket equivalent of get_current_user.

    Browsers can't set custom headers on a WebSocket handshake, so the ID
    token travels as a query param (?token=...) instead of an Authorization
    header. Closes the socket with 4401 (bad token) or 4403 (not allowlisted)
    before accepting on any failure, so the client's onclose handler sees a
    clean, unambiguous auth rejection.
    """
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)
        raise WebSocketDisconnect(code=4401)
    try:
        decoded_token = auth.verify_id_token(token, clock_skew_seconds=60)
    except Exception as e:
        logger.info("WS token verification failed: %s", e)
        await websocket.close(code=4401)
        raise WebSocketDisconnect(code=4401)
    try:
        return _authorize(decoded_token)
    except HTTPException:
        await websocket.close(code=4403)
        raise WebSocketDisconnect(code=4403)
