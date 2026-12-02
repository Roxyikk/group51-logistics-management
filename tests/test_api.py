import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt

from backend.app import ORDER_FIELDS, create_app
from backend.storage import hash_password, new_id, now


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = hash_password("Test123!")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = {"TESTING": True, "DATA_FILE": str(Path(self.temp.name)/"store.json"),
                       "SEED_DEMO": False, "JWT_SECRET": "test-secret-at-least-thirty-two-bytes-long"}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.repo = self.app.extensions["repository"]
        self.users = {}
        def seed(data):
            for name, role in (("admin", "admin"), ("alice", "customer"), ("bob", "customer")):
                user = dict(_id=new_id(), username=name, role=role, password=self.password_hash, createTime=now(), phone="")
                data["users"].append(user)
                self.users[name] = user
        self.repo.transact(seed)
        self.tokens = {}
        for name in self.users:
            result = self.client.post("/api/user/login", json={"username":name,"password":"Test123!"})
            self.assertEqual(result.status_code, 200)
            self.tokens[name] = result.json["data"]["token"]
        self.payload = {field:"测试资料" for field in ORDER_FIELDS}
        self.payload["customerId"] = self.users["alice"]["_id"]

    def tearDown(self):
        self.temp.cleanup()

    def request(self, method, path, user="admin", **kwargs):
        headers = {"Authorization": "Bearer " + self.tokens[user]} if user else {}
        result = self.client.open(path, method=method, headers=headers, **kwargs)
        self.assertEqual(result.status_code, result.json["code"])
        self.assertEqual(set(result.json), {"code", "data", "msg"})
        return result

    def order(self):
        result = self.request("POST", "/api/order", json=self.payload)
        self.assertEqual(result.status_code, 200)
        return result.json["data"]

    def test_authentication_failures(self):
        self.assertEqual(self.request("GET", "/api/order/list", user=None).status_code, 401)
        self.tokens["alice"] = "invalid"
        self.assertEqual(self.request("GET", "/api/order/list", user="alice").status_code, 401)
        self.assertEqual(self.client.post("/api/user/login", json={"username":"alice","password":"wrong"}).status_code, 400)

    def test_expired_token(self):
        stamp = datetime.now(timezone.utc)
        self.tokens["alice"] = jwt.encode({"sub":self.users["alice"]["_id"], "iat":stamp-timedelta(hours=2),
            "exp":stamp-timedelta(hours=1)}, self.config["JWT_SECRET"], algorithm="HS256")
        self.assertEqual(self.request("GET", "/api/user/me", user="alice").status_code, 401)

    def test_registration_cannot_escalate_role(self):
        result=self.client.post("/api/user/register",json={"username":"newuser","password":"Test123!","role":"admin"})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json["data"]["role"],"customer")
        self.assertNotIn("password",result.json["data"])
        self.assertEqual(self.client.post("/api/user/register",json={"username":"NEWUSER","password":"Test123!"}).status_code,400)
        user=next(u for u in self.repo.snapshot()["users"] if u["username"]=="newuser")
        self.assertTrue(user["password"].startswith("$2"))

    def test_customer_cannot_mutate_any_resource(self):
        order=self.order(); oid=order["_id"]
        for method,path,payload in (("POST","/api/order",self.payload),
            ("PUT",f"/api/order/{oid}/status",{"status":"运输中"}),
            ("DELETE",f"/api/order/{oid}",{}),
            ("POST",f"/api/order/{oid}/tracking-nodes",{"location":"A","description":"B"}),
            ("POST","/api/outlet",{"name":"A","address":"B"}),
            ("PUT","/api/outlet/missing",{}),("DELETE","/api/outlet/missing",{})):
            with self.subTest(path=path,method=method):
                self.assertEqual(self.request(method,path,user="alice",json=payload).status_code,403)
        for path in ("/api/user/customers","/api/outlet/list"):
            self.assertEqual(self.request("GET",path,user="alice").status_code,403)

    def test_order_ownership_on_both_endpoints(self):
        order=self.order(); oid=order["_id"]
        self.assertEqual(self.request("GET","/api/order/list",user="bob").json["data"]["total"],0)
        self.assertEqual(self.request("GET","/api/order/list",user="alice").json["data"]["total"],1)
        for suffix in ("","/tracking-nodes"):
            self.assertEqual(self.request("GET",f"/api/order/{oid}{suffix}",user="bob").status_code,403)
            self.assertEqual(self.request("GET",f"/api/order/{oid}{suffix}",user="alice").status_code,200)
            self.assertEqual(self.request("GET",f"/api/order/{oid}{suffix}").status_code,200)

    def test_server_owned_fields_and_status(self):
        self.payload.update(createUserId=self.users["bob"]["_id"],status="已签收",orderNo="FAKE")
        order=self.order()
        self.assertEqual(order["createUserId"],self.users["admin"]["_id"])
        self.assertEqual(order["customerId"],self.users["alice"]["_id"])
        self.assertEqual(order["status"],"待揽收")
        self.assertNotEqual(order["orderNo"],"FAKE")

    def test_edit_contacts_preserves_assignment_and_rejects_stale_edits(self):
        original = self.order()
        path = "/api/order/" + original["_id"]
        payload = dict(self.payload, receiverAddress="Updated destination", expectedUpdateTime=original["updateTime"],
                       customerId=self.users["bob"]["_id"], status="已签收", orderNo="replacement")
        self.assertEqual(self.request("PUT", path, user="alice", json=payload).status_code, 403)
        self.assertEqual(self.request("PUT", path, json=dict(payload, receiverName=" ")).status_code, 400)
        self.assertEqual(self.request("PUT", path, json=payload).status_code, 200)
        current = self.request("GET", path, user="alice").json["data"]
        self.assertEqual(current["receiverAddress"], "Updated destination")
        for key in ("_id", "orderNo", "status", "customerId", "createUserId", "createTime"):
            self.assertEqual(current[key], original[key])
        self.assertEqual(self.request("PUT", path, json=payload).status_code, 409)

    def test_invalid_input_and_pagination(self):
        for payload in ([],{},dict(self.payload,senderName=" "),dict(self.payload,customerId=self.users["admin"]["_id"])):
            self.assertEqual(self.request("POST","/api/order",json=payload).status_code,400)
        for query in ("page=0","page=x","pageSize=101","status=invalid"):
            self.assertEqual(self.request("GET","/api/order/list?"+query).status_code,400)
        self.assertEqual(self.repo.snapshot()["orders"],[])

    def test_filter_and_pages(self):
        first=self.order(); self.order()
        result=self.request("GET","/api/order/list?pageSize=1").json["data"]
        self.assertEqual(result["total"],2);self.assertEqual(len(result["items"]),1)
        self.assertEqual(self.request("GET","/api/order/list?pageSize=1&page=2").json["data"]["items"][0]["_id"],first["_id"])
        self.assertEqual(self.request("GET","/api/order/list?keyword="+first["orderNo"]).json["data"]["total"],1)

    def test_status_transitions_and_terminal_state(self):
        order=self.order();path=f'/api/order/{order["_id"]}/status'
        self.assertEqual(self.request("PUT",path,json={"status":"已签收"}).status_code,400)
        for status in ("运输中","派送中","已签收"):
            result=self.request("PUT",path,json={"status":status})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json["data"]["status"],status)
        self.assertEqual(self.request("PUT",path,json={"status":"运输中"}).status_code,400)

    def test_tracking_sorted_server_owned_and_cascade(self):
        order=self.order();path=f'/api/order/{order["_id"]}'
        self.assertEqual(self.request("GET",path+"/tracking-nodes").json["data"],[])
        for location in ("第一站","第二站"):
            result=self.request("POST",path+"/tracking-nodes",json={"location":location,"description":"已到达",
                "operator":"forged","createTime":"1999"})
            self.assertEqual(result.json["data"]["operator"],"admin")
            self.assertNotEqual(result.json["data"]["createTime"],"1999")
        nodes=self.request("GET",path+"/tracking-nodes",user="alice").json["data"]
        self.assertEqual([n["location"] for n in nodes],["第一站","第二站"])
        self.assertEqual(self.request("GET",path).json["data"]["status"],"待揽收")
        self.assertEqual(self.request("DELETE",path).status_code,200)
        self.assertEqual(self.repo.snapshot()["trackingNodes"],[])
        self.assertEqual(self.request("GET",path+"/tracking-nodes",user="alice").status_code,400)

    def test_outlet_crud_and_uniqueness(self):
        outlet=self.request("POST","/api/outlet",json={"name":"网点A","address":"香港"}).json["data"]
        self.assertEqual(self.request("POST","/api/outlet",json={"name":"网点A","address":"九龙"}).status_code,400)
        path='/api/outlet/'+outlet["_id"]
        self.assertEqual(self.request("PUT",path,json={"name":"网点B","address":"九龙","manager":"陈"}).status_code,200)
        self.assertEqual(self.request("GET","/api/outlet/list").json["data"][0]["name"],"网点B")
        self.assertEqual(self.request("DELETE",path).status_code,200)
        self.assertEqual(self.request("GET","/api/outlet/list").json["data"],[])

    def test_storage_persists_and_failed_write_rolls_back(self):
        order=self.order()
        restarted=create_app(self.config).test_client()
        result=restarted.get('/api/order/'+order["_id"],headers={"Authorization":"Bearer "+self.tokens["admin"]})
        self.assertEqual(result.status_code,200)
        before=self.repo.snapshot()
        with patch.object(self.repo,"_write",side_effect=OSError("disk unavailable")):
            with self.assertLogs(self.app.logger, level="ERROR"):
                result=self.request("POST","/api/order",json=self.payload)
        self.assertEqual(result.status_code,500)
        self.assertEqual(self.repo.snapshot(),before)

    def test_static_files_and_cors(self):
        for path in ("/","/login.html","/order-list.html","/order-add.html","/order-detail.html","/outlet-list.html","/assets/app.js","/assets/style.css"):
            with self.client.get(path) as result:
                self.assertEqual(result.status_code,200)
        result=self.client.options('/api/order',headers={"Origin":"http://localhost:8080","Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"Authorization,Content-Type"})
        self.assertEqual(result.headers["Access-Control-Allow-Origin"],"http://localhost:8080")


if __name__ == "__main__":
    unittest.main()
