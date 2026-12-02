"""Single-process JSON repository. Replace this boundary when integrating MongoDB."""
import copy
import json
import os
import secrets
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import bcrypt


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id():
    return secrets.token_hex(12)


def hash_password(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


class JsonRepository:
    """Atomic writes and serialized transactions within one server process."""
    storage_name = "json"

    def __init__(self, path, seed=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        if not self.path.exists():
            data = {name: [] for name in ("users", "orders", "trackingNodes", "outlets")}
            if seed:
                self.seed(data)
            self._write(data)
        # Validate rather than silently replacing an unreadable data file.
        with self.lock:
            self._read()

    def _read(self):
        with self.path.open(encoding="utf-8") as file:
            data = json.load(file)
        for collection in ("users", "orders", "trackingNodes", "outlets"):
            if not isinstance(data.get(collection), list):
                raise ValueError(f"Invalid collection: {collection}")
        return data

    def _write(self, data):
        descriptor, name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def snapshot(self):
        with self.lock:
            return self._read()

    def get_record(self, collection, record_id):
        return next((row for row in self.snapshot()[collection] if row["_id"] == record_id), None)

    def user_by_name(self, username):
        return next((u for u in self.snapshot()["users"] if u["username"].casefold() == username.casefold()), None)

    def customers(self):
        return [u for u in self.snapshot()["users"] if u["role"] == "customer"]

    def outlets(self):
        return sorted(self.snapshot()["outlets"], key=lambda o: o["createTime"], reverse=True)

    def list_orders(self, customer_id, keyword, status, page, size):
        keyword = keyword.casefold()
        data = self.snapshot()
        rows = [row for row in data["orders"] if
                (customer_id is None or row["customerId"] == customer_id) and
                (not status or row["status"] == status) and
                any(keyword in row[key].casefold() for key in ("orderNo", "senderName", "receiverName"))]
        rows.sort(key=lambda row: (row["createTime"], row["_id"]), reverse=True)
        counts = {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        names = {user["_id"]: user["username"] for user in data["users"]}
        items = [dict(row, customerName=names.get(row["customerId"], "")) for row in rows[(page-1)*size:page*size]]
        return items, counts

    def tracking_nodes(self, order_id):
        nodes = [n for n in self.snapshot()["trackingNodes"] if n["orderId"] == order_id]
        return sorted(nodes, key=lambda n: (n["createTime"], n["_id"]))

    def transact(self, operation, *, scope=None):
        # JSON is one atomic file. MongoDB can use the same operation's read scope.
        with self.lock:
            data = self._read()
            result = operation(data)
            self._write(data)
            return copy.deepcopy(result)

    @staticmethod
    def seed(data):
        stamp = now()
        for username, role, password in (
            ("admin", "admin", "Admin123!"),
            ("customer", "customer", "Customer123!"),
            ("customer2", "customer", "Customer123!"),
        ):
            data["users"].append(dict(_id=new_id(), username=username, role=role,
                                      password=hash_password(password), phone="", createTime=stamp))
        admin, customer, other = data["users"]
        for i, owner in enumerate((customer, customer, other), start=1):
            order = dict(_id=new_id(), orderNo=f"DEMO2026110900{i}",
                         senderName="Mr Chan", senderPhone="91234567", senderAddress="100 Kwun Tong Road, Kowloon, Hong Kong",
                         receiverName="Ms Lam", receiverPhone="92345678", receiverAddress="20 Sha Tin Centre Street, Sha Tin, Hong Kong",
                         status="运输中" if i == 1 else "待揽收", customerId=owner["_id"],
                         createUserId=admin["_id"], createTime=stamp, updateTime=stamp)
            data["orders"].append(order)
            if i == 1:
                data["trackingNodes"].append(dict(_id=new_id(), orderId=order["_id"],
                    location="Kowloon Distribution Centre", description="Shipment collected and in transit.", operator="admin", createTime=stamp))
        data["outlets"].append(dict(_id=new_id(), name="Kowloon Service Outlet", address="100 Kwun Tong Road, Kowloon, Hong Kong",
                                    manager="Manager Chan", phone="23456789", createTime=stamp))
