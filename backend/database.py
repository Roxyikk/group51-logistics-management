"""Atlas/replica-set connection and MongoDB implementation of the repository API."""
import copy
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import certifi
from bson import ObjectId
from mongoengine import connect, disconnect
from mongoengine.connection import get_db
from pymongo.collation import Collation
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from backend.mongodb_models import Order, Outlet, TrackingNode, User

MODELS = {"users": User, "orders": Order, "trackingNodes": TrackingNode, "outlets": Outlet}
ID_FIELDS = {"_id", "customerId", "createUserId", "orderId"}
DATE_FIELDS = {"createTime", "updateTime"}
CONNECTION_HELP = (
    "MongoDB connection failed. Check MONGODB_URI in .env, database credentials, the Atlas IP access list and your network. "
    "Connection details and passwords are not included in this error message."
)


def connect_database(config):
    uri = config.get("MONGODB_URI", "").strip()
    if not uri or "<" in uri or ">" in uri:
        raise RuntimeError("Set a valid MONGODB_URI in the project .env file. Replace all angle-bracket placeholders.")
    if not uri.startswith(("mongodb://", "mongodb+srv://")):
        raise RuntimeError("MONGODB_URI must start with mongodb:// or mongodb+srv://.")
    # Supplying two different database names is ambiguous because URI names win.
    database = config.get("MONGODB_DB", "logistics").strip()
    uri_database = urlsplit(uri).path.lstrip("/")
    if uri_database and uri_database != database:
        raise RuntimeError("The database name in the URI differs from MONGODB_DB. Make them match or remove the name from the URI.")
    client = None
    try:
        client = connect(
            db=database, host=uri, alias="default", tz_aware=True,
            serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=15000,
            tls=True, tlsCAFile=certifi.where(), appname="LogisticsCourseProject",
        )
        # connect() is lazy; ping proves that DNS/TLS/auth/network actually work.
        client.admin.command("ping")
        topology = client.admin.command("hello")
        if not topology.get("setName") and topology.get("msg") != "isdbgrid":
            raise RuntimeError("This storage backend requires a replica set or sharded cluster with transaction support. MongoDB Atlas supports this.")
        return MongoRepository(client, get_db())
    except RuntimeError:
        disconnect(alias="default")
        raise
    except Exception:
        if client is not None:
            disconnect(alias="default")
        raise RuntimeError(CONNECTION_HELP) from None


def api_value(value):
    """Keep the existing front-end contract: string IDs and UTC ISO dates."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or timezone.utc).astimezone(timezone.utc).isoformat(timespec="microseconds")
    if isinstance(value, dict):
        return {key: api_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [api_value(item) for item in value]
    return value


def mongo_document(collection, record):
    values = copy.deepcopy(record)
    for field in ID_FIELDS & values.keys():
        values[field] = ObjectId(values[field])
    for field in DATE_FIELDS & values.keys():
        if isinstance(values[field], str):
            values[field] = datetime.fromisoformat(values[field].replace("Z", "+00:00"))
    values["id"] = values.pop("_id")
    document = MODELS[collection](**values)
    document.validate()
    return document.to_mongo().to_dict()


class MongoRepository:
    """Course-project adapter using validated documents and native transactions.

    Snapshot/diff preserves the original business callbacks. Only changed records
    are written; collections are never cleared or replaced. This intentionally
    favors a small teaching project over large-dataset query performance.
    """
    storage_name = "mongodb"

    def __init__(self, client, database):
        self.client = client
        self.database = database

    def ping(self):
        self.client.admin.command("ping")
        return True

    def prepare(self):
        """Explicit setup command, never invoked merely by checking connection."""
        for model in MODELS.values():
            model.ensure_indexes()
        # Registration/login are case insensitive; enforce this under concurrency.
        self.database.users.create_index(
            [("username", 1)], unique=True, name="username_case_insensitive",
            collation=Collation(locale="en", strength=2),
        )

    def snapshot(self, session=None):
        return {collection: [api_value(record) for record in self.database[collection].find({}, session=session)]
                for collection in MODELS}

    def get_record(self, collection, record_id):
        if not ObjectId.is_valid(record_id):
            return None
        return api_value(self.database[collection].find_one({"_id": ObjectId(record_id)}))

    def user_by_name(self, username):
        return api_value(self.database.users.find_one({"username": re.compile("^" + re.escape(username) + "$", re.I)}))

    def customers(self):
        return [api_value(u) for u in self.database.users.find({"role": "customer"}, {"password": 0})]

    def outlets(self):
        return [api_value(o) for o in self.database.outlets.find().sort("createTime", -1)]

    def tracking_nodes(self, order_id):
        cursor = self.database.trackingNodes.find({"orderId": ObjectId(order_id)})
        return [api_value(node) for node in cursor.sort([("createTime", 1), ("_id", 1)])]

    def list_orders(self, customer_id, keyword, status, page, size):
        match = {}
        if customer_id is not None:
            match["customerId"] = ObjectId(customer_id)
        if status:
            match["status"] = status
        if keyword:
            literal = re.compile(re.escape(keyword), re.IGNORECASE)
            match["$or"] = [{field: literal} for field in ("orderNo", "senderName", "receiverName")]
        offset = (page - 1) * size
        # BSON integers are signed 64-bit. Larger offsets are necessarily empty.
        window = [{"$skip": offset}, {"$limit": size}] if offset < 2**63 else [{"$match": {"_id": None}}]
        result = next(self.database.orders.aggregate([
            {"$match": match},
            {"$sort": {"createTime": -1, "_id": -1}},
            {"$facet": {"items": window, "counts": [{"$group": {"_id": "$status", "n": {"$sum": 1}}}]}},
        ]))
        owners = [o["customerId"] for o in result["items"]]
        names = {u["_id"]: u["username"] for u in self.database.users.find({"_id": {"$in": owners}}, {"username": 1})}
        items = [api_value(dict(o, customerName=names.get(o["customerId"], ""))) for o in result["items"]]
        return items, {row["_id"]: row["n"] for row in result["counts"]}

    def transact(self, operation, *, scope=None):
        def execute(session):
            # Serialize course-project writers across processes too. In particular,
            # adding a node cannot race past another transaction deleting its order.
            self.database["_appState"].update_one(
                {"_id": "write-lock"}, {"$inc": {"revision": 1}}, upsert=True, session=session,
            )
            before = {}
            for collection, ids in (scope or dict.fromkeys(MODELS, {})).items():
                # Scope values are API IDs; invalid IDs should match no record.
                query = {key: ObjectId(value) if ObjectId.is_valid(value) else None
                         for key, value in ids.items()}
                before[collection] = [api_value(record) for record in
                                      self.database[collection].find(query, session=session)]
            after = copy.deepcopy(before)
            result = operation(after)
            # Validate all changed records before writing any of them.
            inserts, changes, removals = [], [], []
            for collection in before:
                old = {record["_id"]: record for record in before[collection]}
                new = {record["_id"]: record for record in after[collection]}
                for record_id in old.keys() - new.keys():
                    removals.append((collection, ObjectId(record_id)))
                for record_id, record in new.items():
                    if record_id not in old:
                        inserts.append((collection, mongo_document(collection, record)))
                    elif record != old[record_id]:
                        changes.append((collection, ObjectId(record_id), mongo_document(collection, record)))
            for collection, document in inserts:
                self.database[collection].insert_one(document, session=session)
            for collection, record_id, document in changes:
                self.database[collection].replace_one({"_id": record_id}, document, session=session)
            for collection, record_id in removals:
                self.database[collection].delete_one({"_id": record_id}, session=session)
            return copy.deepcopy(result)
        with self.client.start_session() as session:
            return session.with_transaction(
                execute, read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"),
                max_commit_time_ms=10000,
            )
