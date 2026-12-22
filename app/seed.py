"""Demo data, identical to the accounts and cars bundled with the Flutter app
(lib/core/data/dummy_users.dart and dummy_cars.dart), so that requests made in the
app about a demo car can be resolved by the server.  Inserted only once, only when
the corresponding phone / VIN does not exist yet."""
import hashlib
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash

DEMO_USERS = [
    # name, phone, password, role, wilaya
    ("Yacine Haddad", "0660123456", "123456", "seller", "31 - Oran"),
    ("Ahmed Benali", "0661234567", "123456", "seller", "16 - Alger"),
    ("Mohamed Amine", "0550000004", "123456", "buyer", "16 - Alger"),
    ("Yacine Benali", "0661223344", "123456", "inspector", "16 - Alger"),
    ("Admin", "0550000000", "admin123", "admin", "16 - Alger"),
]

DEMO_CARS = [
    # seller phone, brand, model, year, vin, transmission, fuel, price, mileage, wilaya, scan_status, description
    ("0660123456", "Volkswagen", "Golf 7", 2018, "WVWZZZAUZJW123456", "Automatic", "Diesel", 3450000, 118000, "31 - Oran", "Verified", "Well maintained, first owner, full service history. Demo listing."),
    ("0660123456", "Renault", "Clio 4", 2017, "VF1RJA00012345678", "Manual", "Petrol", 2250000, 142000, "31 - Oran", "Pending", "City car in good condition, new tyres. Demo listing."),
    ("0661234567", "Peugeot", "208", 2020, "VF3CCHMZ6LT123456", "Manual", "Petrol", 3100000, 64000, "16 - Alger", "Verified", "Low mileage, air conditioning, Bluetooth. Demo listing."),
    ("0661234567", "Hyundai", "Accent", 2019, "KMHCT41DAKU123456", "Automatic", "Petrol", 2750000, 91000, "16 - Alger", "not_scanned", "Comfortable sedan, no accident history declared. Demo listing."),
    ("0660123456", "Toyota", "Corolla", 2021, "JTDKB20U123456789", "Automatic", "Petrol", 4200000, 48000, "31 - Oran", "Verified", "Very clean, original paint, reversing camera. Demo listing."),
    ("0661234567", "Renault", "Symbol", 2016, "VF1LBL00123456789", "Manual", "Diesel", 1850000, 175000, "25 - Constantine", "Pending", "Economical diesel, ideal for daily use. Demo listing."),
]


def client_digest(password: str) -> str:
    """What the Flutter client sends as `password_hash` (SHA-256 hex of the password)."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def seed_demo_data(db):
    now = datetime.now(timezone.utc).isoformat()
    for name, phone, password, role, wilaya in DEMO_USERS:
        if db.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            continue
        cur = db.execute(
            "INSERT INTO users(name,phone,password_hash,wilaya,role,created_at) VALUES(?,?,?,?,?,?)",
            (name, phone, generate_password_hash(client_digest(password)), wilaya, role, now))
        uid = cur.lastrowid
        if role == "seller":
            db.execute("INSERT INTO sellers(user_id,activated_at) VALUES(?,?)", (uid, now))
        elif role == "inspector":
            db.execute("INSERT INTO inspectors(user_id,verification_status,activated_at) VALUES(?,?,?)",
                       (uid, "verified", now))
        db.execute("INSERT INTO wallets(user_id,balance) VALUES(?,?)", (uid, 18000.0))
    for (seller, brand, model, year, vin, trans, fuel, price, km, wilaya, scan, desc) in DEMO_CARS:
        if db.execute("SELECT 1 FROM cars WHERE vin=?", (vin,)).fetchone():
            continue
        row = db.execute("SELECT id FROM users WHERE phone=? AND role='seller'", (seller,)).fetchone()
        if row is None:
            continue
        db.execute("""INSERT INTO cars(seller_id,brand,model,year,vin,price,mileage,transmission,
                   fuel_type,wilaya,description,scan_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (row["id"], brand, model, year, vin, float(price), km, trans, fuel, wilaya, desc, scan, now))
    db.commit()
