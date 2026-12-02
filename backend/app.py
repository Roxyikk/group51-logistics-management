import functools
import os
import re
import secrets
import click
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import jwt
from flask import Flask, g, jsonify, request, send_from_directory
from flask_cors import CORS
from dotenv import load_dotenv
from mongoengine.errors import ValidationError
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.exceptions import HTTPException

from backend.storage import JsonRepository, hash_password, new_id, now

ROOT = Path(__file__).resolve().parents[1]
STATUSES = ["待揽收", "运输中", "派送中", "已签收", "已取消"]
TRANSITIONS = {"待揽收": ["运输中", "已取消"], "运输中": ["派送中", "已取消"],
               "派送中": ["已签收"], "已签收": [], "已取消": []}
ORDER_FIELDS = ["senderName", "senderPhone", "senderAddress", "receiverName", "receiverPhone", "receiverAddress"]


class ApiError(Exception):
    def __init__(self, message, code=400):
        self.message, self.code = message, code


def response(data=None, msg="Success.", code=200):
    return jsonify(code=code, data={} if data is None else data, msg=msg), code


def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ApiError("Request body must be a JSON object.")
    return value


def text_field(value, label, required=True, limit=200):
    if not isinstance(value, str):
        raise ApiError(f"{label} must be text.")
    value = value.strip()
    if required and not value:
        raise ApiError(f"Please enter {label}.")
    if len(value) > limit:
        raise ApiError(f"{label} must not exceed {limit} characters.")
    return value


def public_user(user):
    return {key: value for key, value in user.items() if key != "password"}


def shipment_contacts(payload):
    return {field: text_field(payload.get(field, ""), field, limit=300 if "Address" in field else 60)
            for field in ORDER_FIELDS}


def find_record(data, collection, record_id):
    result = next((item for item in data[collection] if item["_id"] == record_id), None)
    if result is None:
        raise ApiError("Record not found.")
    return result


def authorize_order(order):
    if g.user["role"] != "admin" and order["customerId"] != g.user["_id"]:
        raise ApiError("You do not have access to this shipment.", 403)


def create_app(test_config=None):
    # Read exactly this project's .env. Tests never inherit its remote settings.
    if test_config is None:
        load_dotenv(ROOT / ".env", override=False)
    app = Flask(__name__, static_folder=None)
    app.config.update(DATA_FILE=os.environ.get("LOGISTICS_DATA_FILE", str(ROOT / "data/store.json")),
                      SEED_DEMO=True, JWT_SECRET=os.environ.get("JWT_SECRET"), MAX_CONTENT_LENGTH=64 * 1024)
    app.config.update(
        STORAGE_BACKEND="json" if test_config is not None else os.environ.get("STORAGE_BACKEND", "mongodb"),
        MONGODB_URI=os.environ.get("MONGODB_URI", ""),
        MONGODB_DB=os.environ.get("MONGODB_DB", "logistics"),
    )
    if test_config:
        app.config.update(test_config)
    if app.config["STORAGE_BACKEND"] == "mongodb":
        from backend.database import connect_database
        repository = connect_database(app.config)
    elif app.config["STORAGE_BACKEND"] == "json":
        repository = JsonRepository(app.config["DATA_FILE"], seed=app.config["SEED_DEMO"])
    else:
        raise RuntimeError("STORAGE_BACKEND must be mongodb or json.")
    app.extensions["repository"] = repository
    if not app.config["JWT_SECRET"]:
        secret_path = Path(app.config["DATA_FILE"]).parent / ".jwt-secret"
        secret_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with secret_path.open("x", encoding="utf-8") as file:
                os.chmod(secret_path, 0o600)
                file.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        app.config["JWT_SECRET"] = secret_path.read_text().strip()
    CORS(app, resources={r"/api/*": {"origins": "*"}})

    @app.cli.command("check-db")
    def check_db():
        """Check connectivity without displaying credentials or modifying data."""
        if repository.storage_name != "mongodb":
            raise click.ClickException("JSON storage is active. Set STORAGE_BACKEND to mongodb.")
        repository.ping()
        click.echo("MongoDB connected. Current database: " + app.config["MONGODB_DB"])

    @app.cli.command("init-db")
    def init_db():
        """Create indexes. Does not import local/demo records."""
        if repository.storage_name != "mongodb":
            raise click.ClickException("Enable mongodb storage first.")
        try:
            repository.prepare()
        except Exception:
            raise click.ClickException("Index setup failed. Check database permissions and duplicate records.") from None
        click.echo("Indexes initialized. No demo data was imported.")

    @app.cli.command("create-admin")
    @click.option("--username", prompt="Administrator username")
    @click.password_option(prompt="Administrator password", confirmation_prompt=True)
    def create_admin(username, password):
        """Create an administrator with a hidden password prompt."""
        if not re.fullmatch(r"[A-Za-z0-9_]{3,32}", username):
            raise click.ClickException("Username must contain 3–32 letters, digits or underscores.")
        if len(password) < 8 or len(password.encode()) > 72:
            raise click.ClickException("Password must be at least 8 characters and no more than 72 UTF-8 bytes.")
        def save(data):
            if any(user["username"].casefold() == username.casefold() for user in data["users"]):
                raise click.ClickException("Username already exists. The existing user has not been changed.")
            data["users"].append(dict(_id=new_id(), username=username, password=hash_password(password),
                                      role="admin", phone="", createTime=now()))
        try:
            repository.transact(save, scope={"users": {}})
        except (PyMongoError, ValidationError):
            raise click.ClickException("Administrator creation failed. Check database write permissions, indexes and transaction support.") from None
        click.echo("Administrator created.")

    def authenticated(admin=False):
        def decorate(function):
            @functools.wraps(function)
            def wrapped(*args, **kwargs):
                parts = request.headers.get("Authorization", "").split()
                if len(parts) != 2 or parts[0].lower() != "bearer":
                    raise ApiError("Please sign in first.", 401)
                try:
                    claims = jwt.decode(parts[1], app.config["JWT_SECRET"], algorithms=["HS256"],
                                        options={"require": ["exp", "iat", "sub"]})
                except jwt.InvalidTokenError:
                    raise ApiError("Your session has expired. Please sign in again.", 401)
                g.user = repository.get_record("users", claims["sub"])
                if g.user is None:
                    raise ApiError("User not found. Please sign in again.", 401)
                if admin and g.user["role"] != "admin":
                    raise ApiError("Only administrators can perform this action.", 403)
                return function(*args, **kwargs)
            return wrapped
        return decorate

    @app.errorhandler(ApiError)
    def api_error(error):
        return response(msg=error.message, code=error.code)

    @app.errorhandler(DuplicateKeyError)
    def duplicate_record(error):
        return response(msg="Username, shipment number or outlet name already exists.", code=400)

    @app.errorhandler(ValidationError)
    def invalid_document(error):
        return response(msg="Data does not meet the required format.", code=400)

    @app.errorhandler(PyMongoError)
    def database_error(error):
        # Do not log driver exceptions containing remote hosts/connection details.
        app.logger.error("MongoDB request failed (%s)", type(error).__name__)
        return response(msg="The database could not complete this action. Please try again later.", code=503)

    @app.errorhandler(Exception)
    def unexpected(error):
        if isinstance(error, HTTPException):
            return response(msg=error.description, code=error.code)
        app.logger.exception("Request failed")
        return response(msg="The server could not complete this request. Please try again later.", code=500)

    @app.get("/api/health")
    def health():
        connected = repository.ping() if repository.storage_name == "mongodb" else False
        return response({"storage": repository.storage_name, "databaseConnected": connected})

    @app.post("/api/user/register")
    def register():
        payload = body()
        username = text_field(payload.get("username", ""), "username", limit=32)
        if not re.fullmatch(r"[A-Za-z0-9_]{3,32}", username):
            raise ApiError("Username must contain 3–32 letters, digits or underscores.")
        password = payload.get("password")
        if not isinstance(password, str) or len(password) < 8 or len(password.encode()) > 72:
            raise ApiError("Password must be at least 8 characters and no more than 72 UTF-8 bytes.")
        phone = text_field(payload.get("phone", ""), "phone number", required=False, limit=30)
        # Public registration always creates customers, regardless of supplied role.
        user = dict(_id=new_id(), username=username, password=hash_password(password),
                    role="customer", phone=phone, createTime=now())
        def save(data):
            if any(u["username"].casefold() == username.casefold() for u in data["users"]):
                raise ApiError("Username already exists.")
            data["users"].append(user)
            return public_user(user)
        return response(repository.transact(save, scope={"users": {}}), "Registration successful. Please sign in.")

    @app.post("/api/user/login")
    def login():
        payload = body()
        username = text_field(payload.get("username", ""), "username", limit=32)
        password = payload.get("password")
        user = repository.user_by_name(username)
        if (not isinstance(password, str) or len(password.encode()) > 72 or not user
                or not bcrypt.checkpw(password.encode(), user["password"].encode())):
            raise ApiError("Incorrect username or password.")
        stamp = datetime.now(timezone.utc)
        token = jwt.encode({"sub": user["_id"], "iat": stamp, "exp": stamp + timedelta(hours=8)},
                           app.config["JWT_SECRET"], algorithm="HS256")
        return response({"token": token, "role": user["role"], "user": public_user(user)}, "Signed in successfully.")

    @app.get("/api/user/me")
    @authenticated()
    def me():
        return response(public_user(g.user))

    @app.get("/api/user/customers")
    @authenticated(admin=True)
    def customers():
        return response([public_user(u) for u in repository.customers()])

    @app.get("/api/order/list")
    @authenticated()
    def orders():
        try:
            page, size = int(request.args.get("page", 1)), int(request.args.get("pageSize", 10))
        except ValueError:
            raise ApiError("Pagination parameters must be integers.")
        if page < 1 or size < 1 or size > 100:
            raise ApiError("Page must be greater than 0 and page size must be between 1 and 100.")
        query, status = request.args.get("keyword", "").strip(), request.args.get("status", "")
        if status and status not in STATUSES:
            raise ApiError("Invalid shipment status.")
        owner = None if g.user["role"] == "admin" else g.user["_id"]
        items, counts = repository.list_orders(owner, query, status, page, size)
        return response({"items": items, "total": sum(counts.values()), "page": page, "pageSize": size,
                         "statusCounts": {s: counts.get(s, 0) for s in STATUSES}})

    @app.post("/api/order")
    @authenticated(admin=True)
    def create_order():
        payload = body()
        values = shipment_contacts(payload)
        customer_id = text_field(payload.get("customerId", ""), "customer", limit=24)
        def save(data):
            customer = find_record(data, "users", customer_id)
            if customer["role"] != "customer":
                raise ApiError("The assigned user must be a customer.")
            stamp = now()
            number = "WL" + datetime.now(timezone.utc).strftime("%Y%m%d") + secrets.token_hex(5).upper()
            while any(o["orderNo"] == number for o in data["orders"]):
                number = "WL" + secrets.token_hex(10).upper()
            order = dict(values, _id=new_id(), orderNo=number, customerId=customer_id,
                         createUserId=g.user["_id"], status="待揽收", createTime=stamp, updateTime=stamp)
            data["orders"].append(order)
            return order
        return response(repository.transact(save, scope={"users": {"_id": customer_id}, "orders": {}}),
                        "Shipment created successfully.")

    def readable_order(order_id):
        order = repository.get_record("orders", order_id)
        if order is None:
            raise ApiError("Record not found.")
        authorize_order(order)
        return order

    @app.get("/api/order/<order_id>")
    @authenticated()
    def order_detail(order_id):
        order = readable_order(order_id)
        customer = repository.get_record("users", order["customerId"])
        if customer is None:
            raise ApiError("Assigned customer not found.")
        return response(dict(order, customerName=customer["username"], allowedStatuses=TRANSITIONS[order["status"]]))

    @app.put("/api/order/<order_id>")
    @authenticated(admin=True)
    def edit_order(order_id):
        payload = body()
        values = shipment_contacts(payload)
        def save(data):
            order = find_record(data, "orders", order_id)
            if "expectedUpdateTime" in payload and payload["expectedUpdateTime"] != order["updateTime"]:
                raise ApiError("This shipment changed. Reload the page before editing.", 409)
            order.update(values, updateTime=now())
            return order
        return response(repository.transact(save, scope={"orders": {"_id": order_id}}), "Shipment details updated.")

    @app.put("/api/order/<order_id>/status")
    @authenticated(admin=True)
    def order_status(order_id):
        status = body().get("status")
        if not isinstance(status, str) or status not in STATUSES:
            raise ApiError("Invalid shipment status.")
        def save(data):
            order = find_record(data, "orders", order_id)
            if status not in TRANSITIONS[order["status"]]:
                raise ApiError("This status change is not allowed.")
            order.update(status=status, updateTime=now())
            return order
        return response(repository.transact(save, scope={"orders": {"_id": order_id}}), "Status updated.")

    @app.delete("/api/order/<order_id>")
    @authenticated(admin=True)
    def delete_order(order_id):
        def save(data):
            find_record(data, "orders", order_id)
            data["orders"] = [o for o in data["orders"] if o["_id"] != order_id]
            data["trackingNodes"] = [n for n in data["trackingNodes"] if n["orderId"] != order_id]
        repository.transact(save, scope={"orders": {"_id": order_id}, "trackingNodes": {"orderId": order_id}})
        return response(msg="Shipment and associated tracking events deleted.")

    @app.get("/api/order/<order_id>/tracking-nodes")
    @authenticated()
    def nodes(order_id):
        readable_order(order_id)
        return response(repository.tracking_nodes(order_id))

    @app.post("/api/order/<order_id>/tracking-nodes")
    @authenticated(admin=True)
    def add_node(order_id):
        payload = body()
        location = text_field(payload.get("location", ""), "location", limit=200)
        description = text_field(payload.get("description", ""), "description", limit=1000)
        def save(data):
            find_record(data, "orders", order_id)
            node = dict(_id=new_id(), orderId=order_id, location=location, description=description,
                        operator=g.user["username"], createTime=now())
            data["trackingNodes"].append(node)
            return node
        return response(repository.transact(save, scope={"orders": {"_id": order_id}, "trackingNodes": {"orderId": order_id}}),
                        "Tracking event added.")

    @app.get("/api/outlet/list")
    @authenticated(admin=True)
    def outlets():
        return response(repository.outlets())

    def outlet_values(payload):
        return {field: text_field(payload.get(field, ""), label, required=field in ("name", "address"), limit=300)
                for field, label in (("name", "outlet name"), ("address", "outlet address"), ("manager", "manager"), ("phone", "phone number"))}

    @app.post("/api/outlet")
    @authenticated(admin=True)
    def add_outlet():
        values = outlet_values(body())
        def save(data):
            if any(o["name"] == values["name"] for o in data["outlets"]):
                raise ApiError("Outlet name already exists.")
            outlet = dict(values, _id=new_id(), createTime=now())
            data["outlets"].append(outlet)
            return outlet
        return response(repository.transact(save, scope={"outlets": {}}), "Outlet created.")

    @app.put("/api/outlet/<outlet_id>")
    @authenticated(admin=True)
    def edit_outlet(outlet_id):
        values = outlet_values(body())
        def save(data):
            outlet = find_record(data, "outlets", outlet_id)
            if any(o["name"] == values["name"] and o["_id"] != outlet_id for o in data["outlets"]):
                raise ApiError("Outlet name already exists.")
            outlet.update(values)
            return outlet
        return response(repository.transact(save, scope={"outlets": {}}), "Outlet updated.")

    @app.delete("/api/outlet/<outlet_id>")
    @authenticated(admin=True)
    def delete_outlet(outlet_id):
        def save(data):
            find_record(data, "outlets", outlet_id)
            data["outlets"] = [o for o in data["outlets"] if o["_id"] != outlet_id]
        repository.transact(save, scope={"outlets": {"_id": outlet_id}})
        return response(msg="Outlet deleted.")

    @app.get("/")
    def root():
        return send_from_directory(ROOT / "frontend", "index.html")

    @app.get("/<path:path>")
    def frontend(path):
        return send_from_directory(ROOT / "frontend", path)

    return app
