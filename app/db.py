import os
import sqlite3
from flask import current_app, g
from config import Config

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None


class PgCursorWrapper:
    def __init__(self, cursor):
        self.cursor = cursor
        self.lastrowid = None

    def fetchone(self):
        row = self.cursor.fetchone()
        if row is None:
            return None
        return dict(row)

    def fetchall(self):
        rows = self.cursor.fetchall()
        return [dict(r) for r in rows]

    def __iter__(self):
        rows = self.cursor.fetchall()
        return iter([dict(r) for r in rows])


class DbWrapper:
    def __init__(self, conn, is_postgres=False):
        self.conn = conn
        self.is_postgres = is_postgres

    def execute(self, sql, params=()):
        if self.is_postgres:
            pg_sql = sql.replace("?", "%s")
            clean_sql = pg_sql.strip()
            is_insert = clean_sql.upper().startswith("INSERT INTO")
            if is_insert and "RETURNING" not in clean_sql.upper():
                try:
                    table_name = clean_sql.split("INSERT INTO", 1)[1].strip().split("(")[0].strip().split()[0].lower()
                except Exception:
                    table_name = ""
                pk_col = "user_id" if table_name in ("sellers", "inspectors", "wallets") else "id"
                pg_sql += f" RETURNING {pk_col}"

            cur = self.conn.cursor()
            cur.execute(pg_sql, params)
            wrapper = PgCursorWrapper(cur)
            if is_insert and cur.description is not None:
                row = cur.fetchone()
                if row:
                    for key in ("id", "user_id"):
                        if key in row:
                            wrapper.lastrowid = row[key]
                            break
            return wrapper
        else:
            return self.conn.execute(sql, params)

    def executescript(self, script):
        if self.is_postgres:
            pg_script = script.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
            pg_script = pg_script.replace("REAL", "DOUBLE PRECISION")
            cur = self.conn.cursor()
            statements = [stmt.strip() for stmt in pg_script.split(";") if stmt.strip()]
            for stmt in statements:
                cur.execute(stmt)
            self.conn.commit()
            return PgCursorWrapper(cur)
        else:
            return self.conn.executescript(script)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def get_db():
    if "db" not in g:
        is_testing = current_app.config.get("TESTING", False)
        if not is_testing and psycopg2 is not None:
            db_url = os.environ.get("DATABASE_URL")
            try:
                if db_url:
                    if db_url.startswith("postgres://"):
                        db_url = db_url.replace("postgres://", "postgresql://", 1)
                    conn = psycopg2.connect(db_url, cursor_factory=RealDictCursor)
                else:
                    conn = psycopg2.connect(
                        host=Config.PG_HOST,
                        port=Config.PG_PORT,
                        user=Config.PG_USER,
                        password=Config.PG_PASSWORD,
                        dbname=Config.PG_DATABASE,
                        cursor_factory=RealDictCursor,
                    )
                g.db = DbWrapper(conn, is_postgres=True)
                return g.db
            except Exception as e:
                current_app.logger.warning(
                    f"PostgreSQL connection to {Config.PG_HOST}:{Config.PG_PORT}/{Config.PG_DATABASE} failed ({e}). Falling back to local SQLite database."
                )

        # Fallback to local SQLite database if PostgreSQL is not active or unavailable or in TESTING mode
        path = current_app.config.get("DATABASE", Config.SQLITE_DATABASE)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = DbWrapper(conn, is_postgres=False)

    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      phone TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      wilaya TEXT,
      profile_image TEXT,
      role TEXT NOT NULL CHECK(role IN ('buyer','seller','inspector','admin')),
      created_at TEXT NOT NULL,
      fcm_token TEXT
    );
    CREATE TABLE IF NOT EXISTS sellers (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
      trust_score REAL NOT NULL DEFAULT 5.0,
      completed_trades INTEGER NOT NULL DEFAULT 0,
      mismatch_count INTEGER NOT NULL DEFAULT 0,
      positive_feedback_count INTEGER NOT NULL DEFAULT 0,
      activated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS inspectors (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
      workshop TEXT,
      register_number TEXT,
      artisan_card TEXT,
      obd_certification_number TEXT,
      verification_status TEXT NOT NULL DEFAULT 'pending',
      activated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wallets (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
      balance REAL NOT NULL DEFAULT 18000
    );
    CREATE TABLE IF NOT EXISTS cars (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      seller_id INTEGER NOT NULL REFERENCES sellers(user_id),
      brand TEXT NOT NULL, model TEXT NOT NULL, year INTEGER,
      vin TEXT UNIQUE, price REAL NOT NULL, mileage INTEGER,
      transmission TEXT, fuel_type TEXT, wilaya TEXT,
      description TEXT, image_path TEXT,
      scan_status TEXT NOT NULL DEFAULT 'not_scanned',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS requests (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      car_id INTEGER NOT NULL REFERENCES cars(id),
      requester_id INTEGER NOT NULL REFERENCES users(id),
      requested_id INTEGER NOT NULL REFERENCES users(id),
      request_type TEXT NOT NULL CHECK(request_type IN ('purchase','buyerScan','sellerScan','split')),
      status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','accepted','completed','refused')),
      message TEXT,
      fee REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_cars_seller ON cars(seller_id);
    CREATE INDEX IF NOT EXISTS idx_requests_requester ON requests(requester_id);
    """)

    try:
        db.execute("ALTER TABLE users ADD COLUMN fcm_token TEXT")
    except Exception:
        pass

    db.commit()


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()
        if app.config.get("SEED_DEMO_DATA", True):
            from .seed import seed_demo_data
            seed_demo_data(get_db())
