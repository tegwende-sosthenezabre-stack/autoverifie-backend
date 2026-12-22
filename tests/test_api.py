import hashlib
import os
import tempfile
import unittest
from app import create_app


def digest(password):
    return hashlib.sha256(password.encode()).hexdigest()


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test.db")
        self.app = create_app({"TESTING": True, "DATABASE": db_path})
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def register(self, phone, role, password="test-password", **extra):
        return self.client.post("/api/auth/register", json={
            "name": "Test " + role, "phone": phone, "password_hash": digest(password),
            "role": role, "wilaya": "16 - Alger", **extra})

    # ---- auth -----------------------------------------------------------
    def test_health_and_register_login(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.register("0550999001", "seller").status_code, 201)
        login = self.client.post("/api/auth/login", json={
            "phone": "0550999001", "password_hash": digest("test-password")})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["user"]["role"], "seller")

    def test_wrong_password_and_duplicate_phone(self):
        self.register("0550999002", "buyer")
        bad = self.client.post("/api/auth/login", json={
            "phone": "0550999002", "password_hash": digest("nope")})
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(self.register("0550999002", "buyer").status_code, 409)

    def test_fcm_token_update(self):
        self.register("0550999010", "inspector")
        res = self.client.post("/api/users/fcm-token", json={
            "phone": "0550999010",
            "fcm_token": "test-fcm-token-12345"
        })
        self.assertEqual(res.status_code, 200)
        with self.app.app_context():
            from app.db import get_db
            token = get_db().execute("SELECT fcm_token FROM users WHERE phone='0550999010'").fetchone()[0]
        self.assertEqual(token, "test-fcm-token-12345")

    def test_admin_cannot_self_register_and_bad_digest_rejected(self):
        self.assertEqual(self.register("0550999003", "admin").status_code, 400)
        r = self.client.post("/api/auth/register", json={
            "name": "x", "phone": "0550999004", "password_hash": "plain", "role": "buyer"})
        self.assertEqual(r.status_code, 400)

    def test_password_is_not_stored_as_the_raw_digest(self):
        self.register("0550999005", "buyer")
        with self.app.app_context():
            from app.db import get_db
            stored = get_db().execute(
                "SELECT password_hash FROM users WHERE phone='0550999005'").fetchone()[0]
        self.assertNotEqual(stored, digest("test-password"))

    # ---- demo data shipped with the Flutter app --------------------------
    def test_demo_accounts_and_cars_are_seeded(self):
        login = self.client.post("/api/auth/login", json={
            "phone": "0660123456", "password_hash": digest("123456")})
        self.assertEqual(login.status_code, 200)
        cars = self.client.get("/api/cars").get_json()["cars"]
        self.assertGreaterEqual(len(cars), 6)

    def test_numeric_ids_still_work(self):
        login = self.client.post("/api/auth/login", json={
            "phone": "0660123456", "password_hash": digest("123456")})
        uid = login.get_json()["user"]["id"]
        res = self.client.get(f"/api/requests?user_id={uid}")
        self.assertEqual(res.status_code, 200)

    # ---- marketplace listings (cars) ------------------------------------
    def test_create_car_by_phone_is_idempotent_and_rejects_foreign_vin(self):
        self.register("0550999006", "seller")
        car = {
            "seller_phone": "0550999006", "brand": "Peugeot", "model": "208",
            "year": 2021, "vin": "VF3CCXYZ123456789", "price": 2800000.0,
            "mileage": 45000, "transmission": "Manual", "fuel_type": "Petrol",
            "wilaya": "16 - Alger", "description": "Mint condition",
        }
        res1 = self.client.post("/api/cars", json=car)
        self.assertEqual(res1.status_code, 201)
        res2 = self.client.post("/api/cars", json=car)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res1.get_json()["car"]["id"], res2.get_json()["car"]["id"])

        car["seller_phone"] = "0550999007"
        self.register("0550999007", "seller")
        self.assertEqual(self.client.post("/api/cars", json=car).status_code, 409)

    def test_buyer_cannot_publish_car(self):
        self.register("0550999008", "buyer")
        car = {"seller_phone": "0550999008", "brand": "Renault", "model": "Clio",
               "price": 2000000.0}
        self.assertEqual(self.client.post("/api/cars", json=car).status_code, 403)

    # ---- requests -------------------------------------------------------
    def test_request_flow_by_phone_and_vin(self):
        self.register("0550999020", "seller")
        self.register("0550999021", "buyer")
        car = self.client.post("/api/cars", json={
            "seller_phone": "0550999020", "brand": "Golf", "model": "7",
            "year": 2018, "vin": "TESTVIN123456789", "price": 3200000.0,
        }).get_json()["car"]

        req = self.client.post("/api/requests", json={
            "car_vin": "TESTVIN123456789", "requester_phone": "0550999021",
            "request_type": "purchase", "message": "Interested!",
        }).get_json()["request"]
        self.assertEqual(req["status"], "pending")

        self.assertEqual(self.client.post("/api/requests", json={
            "car_id": car["id"], "requester_phone": "0550999021",
            "request_type": "purchase"
        }).status_code, 409)

        buyer_try = self.client.patch(f"/api/requests/{req['id']}", json={
            "actor_phone": "0550999021", "status": "accepted"})
        self.assertEqual(buyer_try.status_code, 403)

        ok = self.client.patch(f"/api/requests/{req['id']}", json={
            "actor_phone": "0550999020", "status": "accepted"})
        self.assertEqual(ok.status_code, 200)

        for phone in ("0550999020", "0550999021"):
            got = self.client.get(f"/api/requests?phone={phone}").get_json()["requests"]
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]["status"], "accepted")

    def test_request_validation(self):
        self.assertEqual(self.client.get("/api/requests").status_code, 400)
        r = self.client.post("/api/requests", json={"car_vin": "NOPE", "requester_phone": "0550999021",
                                                    "request_type": "purchase"})
        self.assertEqual(r.status_code, 404)
        r = self.client.post("/api/requests", json={"car_vin": "WVWZZZAUZJW123456",
                                                    "requester_phone": "0550999099",
                                                    "request_type": "purchase"})
        self.assertEqual(r.status_code, 404)
        r = self.client.post("/api/requests", json={"car_vin": "WVWZZZAUZJW123456",
                                                    "requester_phone": "0660123456",
                                                    "request_type": "purchase"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
