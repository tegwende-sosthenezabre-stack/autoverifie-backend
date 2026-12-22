from flask import Flask
from .db import init_app
from .routes import api
from .notifications import init_firebase

try:
    from flask_cors import CORS
except ImportError:
    CORS = None


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(app.instance_path) + "/autoverifie_server.db",
        JSON_SORT_KEYS=False,
        SEED_DEMO_DATA=True,
    )
    if test_config:
        app.config.update(test_config)

    if CORS is not None:
        CORS(app, resources={r"/api/*": {"origins": "*"}})
    else:
        @app.after_request
        def add_cors_headers(response):
            response.headers.setdefault("Access-Control-Allow-Origin", "*")
            response.headers.setdefault("Access-Control-Allow-Headers", "Content-Type")
            response.headers.setdefault("Access-Control-Allow-Methods", "GET,POST,PATCH,OPTIONS")
            return response

    init_app(app)
    init_firebase(app)
    app.register_blueprint(api, url_prefix="/api")

    @app.get("/")
    def index():
        return {"name": "AutoVerifie API", "status": "running", "health": "/api/health"}

    return app
