"""MongoEngine models. Connection setup lives in database.py, not in this file."""
from datetime import datetime, timezone

from mongoengine import DateTimeField, Document, ObjectIdField, StringField


def utc_now():
    return datetime.now(timezone.utc)


class User(Document):
    meta = {"collection": "users", "auto_create_index": False}
    username = StringField(required=True, unique=True, max_length=32)
    password = StringField(required=True)
    role = StringField(required=True, choices=("admin", "customer"))
    phone = StringField(default="")
    createTime = DateTimeField(default=utc_now)


class Order(Document):
    meta = {"collection": "orders", "indexes": [("customerId", "-createTime", "-id"),
            ("-createTime", "-id")], "auto_create_index": False}
    orderNo = StringField(required=True, unique=True)
    senderName = StringField(required=True)
    senderPhone = StringField(required=True)
    senderAddress = StringField(required=True)
    receiverName = StringField(required=True)
    receiverPhone = StringField(required=True)
    receiverAddress = StringField(required=True)
    status = StringField(required=True, choices=("待揽收", "运输中", "派送中", "已签收", "已取消"), default="待揽收")
    createUserId = ObjectIdField(required=True)
    customerId = ObjectIdField(required=True)
    createTime = DateTimeField(default=utc_now)
    updateTime = DateTimeField(default=utc_now)


class TrackingNode(Document):
    meta = {"collection": "trackingNodes", "indexes": [("orderId", "createTime")], "auto_create_index": False}
    orderId = ObjectIdField(required=True)
    location = StringField(required=True)
    description = StringField(required=True)
    operator = StringField(required=True)
    createTime = DateTimeField(default=utc_now)


class Outlet(Document):
    meta = {"collection": "outlets", "auto_create_index": False}
    name = StringField(required=True, unique=True)
    address = StringField(required=True)
    manager = StringField(default="")
    phone = StringField(default="")
    createTime = DateTimeField(default=utc_now)
