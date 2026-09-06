import os
import json
from pathlib import Path
from fastapi import Request, HTTPException, Depends
from firebase_admin import credentials, auth, initialize_app
from backend.settings import settings

# Initialize Firebase app only once
if settings.firebase_service_account_json and settings.firebase_service_account_json.exists():
    cred = credentials.Certificate(str(settings.firebase_service_account_json))
    try:
        initialize_app(cred)
    except ValueError:
        pass # Already initialized

def verify_firebase_token(request: Request):
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")
    
    id_token = auth_header.split(" ")[1]
    
    # For local development before Firebase is fully configured, allow bypass if token is "test-token"
    if id_token == "test-token" and (not settings.firebase_service_account_json or not settings.firebase_service_account_json.exists()):
        return {"uid": "test-user", "email": "test@example.com"}
        
    try:
        decoded_token = auth.verify_id_token(id_token)
        return decoded_token
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")

async def get_current_user(token: dict = Depends(verify_firebase_token)):
    return token
