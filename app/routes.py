import re
from datetime import datetime, timezone
from flask import Blueprint, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash
from .db import get_db

api = Blueprint("api", __name__)
ROLES = {"buyer", "seller", "inspector"}          # roles that may self-register
REQUEST_TYPES = {"purchase", "buyerScan", "sellerScan", "split"}
REQUEST_STATUSES = {"pending", "accepted", "completed", "refused"}
# Status changes a request's recipient may make.
RECIPIENT_STATUSES = {"accepted", "refused", "completed"}


def now():
    return datetime.now(timezone.utc).isoformat()


def error(message, status):
    return jsonify({"error": message}), status


def user_json(row):
    return {"id": row["id"], "name": row["name"], "phone": row["phone"],
            "wilaya": row["wilaya"], "profile_image": row["profile_image"],
            "role": row["role"], "created_at": row["created_at"]}


def find_user(db, user_id=None, phone=None):
    """Resolve a user by numeric id or by phone number (the identity the app uses)."""
    if user_id is not None and str(user_id).strip() != "":
        try:
            return db.execute("SELECT * FROM users WHERE id=?", (int(user_id),)).fetchone()
        except (TypeError, ValueError):
            return None
    if phone is not None and str(phone).strip() != "":
        return db.execute("SELECT * FROM users WHERE phone=?", (str(phone).strip(),)).fetchone()
    return None


CAR_SELECT = """SELECT cars.*, users.name AS seller_name, users.phone AS seller_phone,
    sellers.trust_score FROM cars JOIN users ON users.id=cars.seller_id
    LEFT JOIN sellers ON sellers.user_id=cars.seller_id"""


@api.get("/")
def api_index():
    return jsonify({"message": "AutoVerifie API endpoints", "health": "/api/health"})


@api.get("/health")
def health():
    db = get_db()
    db.execute("SELECT 1")
    db_type = "postgresql" if getattr(db, "is_postgres", False) else "sqlite"
    return jsonify({"status": "ok", "database": db_type})


@api.post("/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    required = ("name", "phone", "password_hash", "role")
    if any(not str(data.get(key, "")).strip() for key in required):
        return error("name, phone, password_hash and role are required", 400)
    role = str(data["role"]).strip().lower()
    if role not in ROLES:
        return error("Invalid account type", 400)
    phone = str(data["phone"]).strip()
    digest = str(data["password_hash"]).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return error("password_hash must be a SHA-256 hex digest", 400)
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
        return error("This phone number is already registered", 409)
    try:
        cursor = db.execute(
            "INSERT INTO users(name,phone,password_hash,wilaya,profile_image,role,created_at) VALUES(?,?,?,?,?,?,?)",
            (str(data["name"]).strip(), phone,
             # The client digest is hashed again with a per-user salt before storage.
             generate_password_hash(digest),
             data.get("wilaya"), data.get("profile_image"), role, now()),
        )
        user_id = cursor.lastrowid
        timestamp = now()
        if role == "seller":
            db.execute("INSERT INTO sellers(user_id,activated_at) VALUES(?,?)", (user_id, timestamp))
        elif role == "inspector":
            db.execute("""INSERT INTO inspectors(user_id,workshop,register_number,artisan_card,
                       obd_certification_number,activated_at) VALUES(?,?,?,?,?,?)""",
                       (user_id, data.get("workshop"), data.get("register_number"),
                        data.get("artisan_card"), data.get("obd_certification"), timestamp))
        db.execute("INSERT INTO wallets(user_id,balance) VALUES(?,?)", (user_id, 18000.0))
        db.commit()
    except Exception:
        db.rollback()
        raise
    row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return jsonify({"message": "Account created", "user": user_json(row)}), 201


@api.post("/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    phone = str(data.get("phone", "")).strip()
    digest = str(data.get("password_hash", "")).strip().lower()
    if not phone or not digest:
        return error("phone and password_hash are required", 400)
    row = get_db().execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
    if row is None or not check_password_hash(row["password_hash"], digest):
        return error("Incorrect phone number or password", 401)
    return jsonify({"message": "Login successful", "user": user_json(row)})


@api.post("/users/fcm-token")
def update_fcm_token():
    data = request.get_json(silent=True) or {}
    phone = str(data.get("phone", "")).strip()
    fcm_token = str(data.get("fcm_token", "")).strip()

    if not phone or not fcm_token:
        return error("phone and fcm_token are required", 400)

    db = get_db()
    user = find_user(db, phone=phone)
    if not user:
        return error("User not found", 404)

    db.execute("UPDATE users SET fcm_token=? WHERE id=?", (fcm_token, user["id"]))
    db.commit()
    return jsonify({"message": "FCM token updated successfully", "phone": phone}), 200


@api.get("/cars")
def list_cars():
    query, args = CAR_SELECT, []
    filters = []
    for param, column in (("seller_phone", "users.phone"), ("scan_status", "cars.scan_status"),
                          ("vin", "cars.vin")):
        value = request.args.get(param)
        if value:
            filters.append(f"{column}=?")
            args.append(value)
    if filters:
        query += " WHERE " + " AND ".join(filters)
    rows = get_db().execute(query + " ORDER BY cars.id DESC", args).fetchall()
    return jsonify({"cars": [dict(row) for row in rows]})


@api.post("/cars")
def create_car():
    data = request.get_json(silent=True) or {}
    for key in ("brand", "model", "price"):
        if data.get(key) is None or str(data.get(key)).strip() == "":
            return error("seller (seller_id or seller_phone), brand, model and price are required", 400)
    db = get_db()
    seller = find_user(db, data.get("seller_id"), data.get("seller_phone"))
    if seller is None:
        return error("Seller account not found", 404)
    if seller["role"] != "seller":
        return error("Only seller accounts can publish cars", 403)
    try:
        price = float(data["price"])
    except (TypeError, ValueError):
        return error("price must be a number", 400)
    vin = (str(data["vin"]).strip().upper() or None) if data.get("vin") else None
    if vin:
        existing = db.execute(CAR_SELECT + " WHERE cars.vin=?", (vin,)).fetchone()
        if existing is not None:
            if existing["seller_id"] == seller["id"]:
                # Idempotent: the app may re-send a listing it already published.
                return jsonify({"message": "Car already exists", "car": dict(existing)}), 200
            return error("VIN already exists", 409)
    cursor = db.execute("""INSERT INTO cars(seller_id,brand,model,year,vin,price,mileage,
        transmission,fuel_type,wilaya,description,image_path,scan_status,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (seller["id"], data["brand"], data["model"], data.get("year"), vin,
         price, data.get("mileage"), data.get("transmission"), data.get("fuel_type"),
         data.get("wilaya"), data.get("description"), data.get("image_path"),
         data.get("scan_status", "not_scanned"), data.get("created_at", now())))
    db.commit()
    row = db.execute(CAR_SELECT + " WHERE cars.id=?", (cursor.lastrowid,)).fetchone()
    return jsonify({"message": "Car created", "car": dict(row)}), 201


@api.get("/requests")
def list_requests():
    db = get_db()
    user = find_user(db, request.args.get("user_id"), request.args.get("phone"))
    if user is None:
        if request.args.get("user_id") or request.args.get("phone"):
            return error("User not found", 404)
        return error("user_id or phone query parameter is required", 400)
    rows = db.execute("""SELECT * FROM requests WHERE requester_id=? OR requested_id=?
        ORDER BY id DESC""", (user["id"], user["id"])).fetchall()
    return jsonify({"requests": [dict(row) for row in rows]})


@api.post("/requests")
def create_request():
    data = request.get_json(silent=True) or {}
    if data.get("request_type") is None or (
            data.get("car_id") is None and not data.get("car_vin")):
        return error("car_id (or car_vin), requester (requester_id or requester_phone) "
                     "and request_type are required", 400)
    if data["request_type"] not in REQUEST_TYPES:
        return error("Invalid request_type", 400)
    db = get_db()
    if data.get("car_id") is not None:
        try:
            car = db.execute("SELECT id, seller_id FROM cars WHERE id=?", (int(data["car_id"]),)).fetchone()
        except (TypeError, ValueError):
            car = None
    else:
        car = db.execute("SELECT id, seller_id FROM cars WHERE vin=?",
                         (str(data["car_vin"]).strip().upper(),)).fetchone()
    if car is None:
        return error("Car not found", 404)
    requester = find_user(db, data.get("requester_id"), data.get("requester_phone"))
    if requester is None:
        return error("Requester account not found", 404)
    if car["seller_id"] == requester["id"]:
        return error("You cannot request your own car", 400)
    existing = db.execute("""SELECT id FROM requests WHERE car_id=? AND requester_id=?
        AND request_type=? AND status IN ('pending','accepted')""",
        (car["id"], requester["id"], data["request_type"])).fetchone()
    if existing:
        return error("An active request already exists", 409)
    try:
        fee = float(data.get("fee", 0))
    except (TypeError, ValueError):
        return error("fee must be a number", 400)
    cursor = db.execute("""INSERT INTO requests(car_id,requester_id,requested_id,request_type,
        status,message,fee,created_at) VALUES(?,?,?,?,?,?,?,?)""",
        (car["id"], requester["id"], car["seller_id"], data["request_type"],
         "pending", data.get("message"), fee, now()))
    db.commit()
    row = db.execute("SELECT * FROM requests WHERE id=?", (cursor.lastrowid,)).fetchone()
    return jsonify({"message": "Request created", "request": dict(row)}), 201


@api.patch("/requests/<int:request_id>")
def update_request(request_id):
    """The person the request was addressed to accepts / refuses / completes it."""
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in REQUEST_STATUSES:
        return error("status must be one of: " + ", ".join(sorted(REQUEST_STATUSES)), 400)
    db = get_db()
    row = db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    if row is None:
        return error("Request not found", 404)
    actor = find_user(db, data.get("actor_id"), data.get("actor_phone"))
    if actor is None:
        return error("actor_id or actor_phone is required", 400)
    if actor["id"] != row["requested_id"] or status not in RECIPIENT_STATUSES:
        return error("Only the recipient of a request can accept, refuse or complete it", 403)
    if row["status"] in ("refused", "completed"):
        return error("This request is already closed", 409)
    db.execute("UPDATE requests SET status=? WHERE id=?", (status, request_id))
    db.commit()
    row = db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    return jsonify({"message": "Request updated", "request": dict(row)})
