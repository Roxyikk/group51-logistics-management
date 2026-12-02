"""Offline adapter tests. mongomock does not test real server transactions/TLS."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import mongomock
from bson import ObjectId
from mongoengine import ValidationError
from pymongo.errors import ConnectionFailure, DuplicateKeyError

from backend.app import create_app
from backend.database import MongoRepository, api_value, connect_database, mongo_document
from backend.storage import hash_password, new_id, now


class MongoRepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = hash_password("Test123!")

    def setUp(self):
        self.database = mongomock.MongoClient(tz_aware=True).logistics
        self.client = MagicMock()
        session = self.client.start_session.return_value.__enter__.return_value
        session.with_transaction.side_effect = lambda callback, **options: callback(None)
        self.repository = MongoRepository(self.client, self.database)
        self.admin = dict(_id=new_id(), username="admin", role="admin", password=self.password, phone="", createTime=now())
        self.customer = dict(self.admin, _id=new_id(), username="customer", role="customer")
        self.repository.transact(lambda data: data["users"].extend([self.admin, self.customer]))

    def test_bson_roundtrip(self):
        stored = self.database.users.find_one({"username": "admin"})
        self.assertIsInstance(stored["_id"], ObjectId)
        self.assertIsInstance(stored["createTime"], datetime)
        restored = self.repository.snapshot()["users"][0]
        self.assertEqual(restored["_id"], self.admin["_id"])
        self.assertEqual(datetime.fromisoformat(restored["createTime"]).tzinfo, timezone.utc)

    def test_model_validation_before_any_business_write(self):
        before = self.repository.snapshot()
        def invalid(data):
            data["users"].append(dict(self.admin, _id=new_id(), username="extra"))
            data["outlets"].append(dict(_id=new_id(), name="缺少地址", createTime=now()))
        with self.assertRaises(ValidationError):
            self.repository.transact(invalid)
        self.assertEqual(self.repository.snapshot(), before)

    def test_only_changed_record_written(self):
        before = self.database.users.find_one({"username": "customer"})
        def update(data):
            next(u for u in data["users"] if u["username"] == "admin")["phone"] = "91234567"
        self.repository.transact(update)
        self.assertEqual(self.database.users.find_one({"username": "customer"}), before)
        self.assertEqual(self.database.users.find_one({"username": "admin"})["phone"], "91234567")
        self.client.start_session.assert_called()

    def test_api_uses_mongodb_adapter_and_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("backend.database.connect_database", return_value=self.repository):
                app = create_app({"TESTING": True, "STORAGE_BACKEND": "mongodb", "JWT_SECRET": "test-at-least-32-byte-signing-secret", "DATA_FILE": str(Path(directory)/"unused.json")})
            client = app.test_client()
            admin_token = client.post("/api/user/login", json={"username":"admin", "password":"Test123!"}).json["data"]["token"]
            customer_token = client.post("/api/user/login", json={"username":"customer", "password":"Test123!"}).json["data"]["token"]
            admin_header = {"Authorization":"Bearer " + admin_token}
            customer_header = {"Authorization":"Bearer " + customer_token}
            payload = dict(customerId=self.customer["_id"], senderName="陈", senderPhone="123", senderAddress="香港", receiverName="林", receiverPhone="456", receiverAddress="九龙")
            result = client.post("/api/order", json=payload, headers=admin_header)
            self.assertEqual(result.status_code, 200, result.json)
            order = result.json["data"]
            stored = self.database.orders.find_one()
            self.assertIsInstance(stored["customerId"], ObjectId)
            self.assertEqual(str(stored["customerId"]), self.customer["_id"])
            path = "/api/order/" + order["_id"]
            changed = dict(payload, receiverAddress="New address")
            self.assertEqual(client.put(path, json=changed, headers=admin_header).status_code, 200)
            result = client.get("/api/order/list?keyword=" + order["orderNo"].lower(), headers=customer_header)
            self.assertEqual(result.json["data"]["items"][0]["receiverAddress"], "New address")
            self.assertEqual(result.json["data"]["items"][0]["customerName"], "customer")
            self.assertEqual(client.get(path, headers=customer_header).status_code, 200)
            self.assertEqual(client.post("/api/order", json=payload, headers=customer_header).status_code, 403)
            result = client.post(path+"/tracking-nodes", json={"location":"九龙", "description":"已揽收"}, headers=admin_header)
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(client.get(path+"/tracking-nodes", headers=customer_header).json["data"][0]["operator"], "admin")
            result = client.put(path+"/status", json={"status":"运输中"}, headers=admin_header)
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(self.database.orders.find_one()["status"], "运输中")
            health = client.get("/api/health").json["data"]
            self.assertEqual(health, {"storage":"mongodb", "databaseConnected":True})
            self.assertEqual(client.delete(path, headers=admin_header).status_code, 200)
            self.assertEqual(self.database.orders.count_documents({}), 0)
            self.assertEqual(self.database.trackingNodes.count_documents({}), 0)
            self.assertFalse(Path(directory, "unused.json").exists())

    def test_duplicate_database_errors_are_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("backend.database.connect_database", return_value=self.repository):
                app = create_app({"TESTING":True,"STORAGE_BACKEND":"mongodb","JWT_SECRET":"test-at-least-32-byte-signing-secret","DATA_FILE":str(Path(directory)/"unused.json")})
            with patch.object(self.repository,"transact",side_effect=DuplicateKeyError("private-database-details")):
                response = app.test_client().post("/api/user/register",json={"username":"another","password":"Test123!"})
            self.assertEqual(response.status_code,400)
            self.assertNotIn("private-database-details", response.get_data(as_text=True))

    def test_admin_command_does_not_overwrite_user(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("backend.database.connect_database", return_value=self.repository):
                app = create_app({"TESTING":True,"STORAGE_BACKEND":"mongodb","JWT_SECRET":"test-at-least-32-byte-signing-secret","DATA_FILE":str(Path(directory)/"unused.json")})
            runner = app.test_cli_runner()
            result = runner.invoke(args=["create-admin", "--username", "admin"], input="Another123!\nAnother123!\n")
            self.assertNotEqual(result.exit_code,0)
            self.assertIn("Username already exists",result.output)
            self.assertEqual(self.database.users.find_one({"username":"admin"})["password"],self.password)


class MongoConnectionTests(unittest.TestCase):
    def test_missing_uri_has_actionable_error(self):
        with self.assertRaisesRegex(RuntimeError,"MONGODB_URI"):
            connect_database({"MONGODB_URI":""})

    def test_placeholder_and_database_mismatch(self):
        with self.assertRaisesRegex(RuntimeError,"placeholders"):
            connect_database({"MONGODB_URI":"mongodb+srv://<user>:<password>@host/"})
        with self.assertRaisesRegex(RuntimeError,"differs"):
            connect_database({"MONGODB_URI":"mongodb+srv://user:pass@host/other","MONGODB_DB":"logistics"})

    def test_connection_failure_never_displays_credentials(self):
        with patch("backend.database.connect",side_effect=ConnectionFailure("secret-password")):
            with self.assertRaises(RuntimeError) as result:
                connect_database({"MONGODB_URI":"mongodb+srv://user:secret-password@host/"})
        self.assertNotIn("secret-password",str(result.exception))
        self.assertTrue(result.exception.__suppress_context__)

    def test_ping_and_replica_set_are_checked_without_writes(self):
        client = MagicMock()
        client.admin.command.side_effect = [{"ok":1},{"setName":"atlas-test"}]
        with patch("backend.database.connect",return_value=client), patch("backend.database.get_db"):
            repository=connect_database({"MONGODB_URI":"mongodb+srv://user:pass@host/","MONGODB_DB":"logistics"})
        self.assertIsInstance(repository,MongoRepository)
        self.assertEqual([call.args[0] for call in client.admin.command.call_args_list],["ping","hello"])
        client.start_session.assert_not_called()

    def test_standalone_rejected(self):
        client=MagicMock()
        client.admin.command.side_effect=[{"ok":1},{"ok":1}]
        with patch("backend.database.connect",return_value=client),patch("backend.database.disconnect"):
            with self.assertRaisesRegex(RuntimeError,"replica set"):
                connect_database({"MONGODB_URI":"mongodb://user:pass@host/"})


if __name__ == "__main__":
    unittest.main()
