import json
import os
from flask import current_app

_firebase_initialized = False

try:
    import firebase_admin
    from firebase_admin import credentials, messaging
except ImportError:
    firebase_admin = None
    credentials = None
    messaging = None


def init_firebase(app):
    global _firebase_initialized
    if _firebase_initialized or firebase_admin is None:
        return

    # 1. Try reading from SERVICE_ACCOUNT_KEY_JSON environment variable (for Render / Heroku / Cloud)
    env_json = os.environ.get("SERVICE_ACCOUNT_KEY_JSON")
    if env_json:
        try:
            cred_dict = json.loads(env_json)
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred)
            _firebase_initialized = True
            app.logger.info("Firebase Admin SDK initialized successfully from SERVICE_ACCOUNT_KEY_JSON environment variable.")
            return
        except Exception as e:
            app.logger.error(f"Failed to initialize Firebase Admin SDK from environment variable: {e}")

    # 2. Try reading from serviceAccountKey.json file on disk (for local dev)
    backend_dir = os.path.abspath(os.path.join(app.root_path, ".."))
    possible_paths = [
        os.path.join(backend_dir, "serviceAccountKey.json"),
        os.path.join(backend_dir, "serviceAccountKey.json.json"),
        "serviceAccountKey.json",
        "serviceAccountKey.json.json",
    ]

    key_path = None
    for p in possible_paths:
        if os.path.exists(p):
            key_path = p
            break

    if key_path and os.path.exists(key_path):
        try:
            cred = credentials.Certificate(key_path)
            firebase_admin.initialize_app(cred)
            _firebase_initialized = True
            app.logger.info(f"Firebase Admin SDK initialized successfully using {os.path.basename(key_path)}.")
        except Exception as e:
            app.logger.error(f"Failed to initialize Firebase Admin SDK: {e}")
    else:
        app.logger.warning(
            "serviceAccountKey.json not found and SERVICE_ACCOUNT_KEY_JSON env var is missing. FCM push notifications disabled."
        )


def send_push_notification(fcm_token, title, body, data=None):
    if not _firebase_initialized or messaging is None or not fcm_token:
        return None

    try:
        string_data = {str(k): str(v) for k, v in (data or {}).items()}
        message = messaging.Message(
            notification=messaging.Notification(
                title=title,
                body=body,
            ),
            data=string_data,
            token=fcm_token,
        )
        response = messaging.send(message)
        return response
    except Exception as e:
        print(f"Error sending FCM notification: {e}")
        return None
