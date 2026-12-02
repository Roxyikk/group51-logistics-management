"""Run the final workload on a disposable local MongoDB replica set.

python -m tests.final_system_check --mongod PATH_TO_MONGOD --channel msedge
Uses loopback and a new temporary data directory, independent of the project .env.
"""
import argparse
import json
import logging
import math
import os
import socket
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from bson import ObjectId
from flask import g
from mongoengine import connect, disconnect
from playwright.sync_api import expect, sync_playwright
from pymongo import MongoClient
from waitress import create_server

from backend.app import ORDER_FIELDS, create_app
from backend.database import MongoRepository
from backend.storage import hash_password, new_id, now


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def local_mongo(executable, directory, port, initialize):
    process = subprocess.Popen([
        executable, "--dbpath", directory, "--port", str(port), "--bind_ip", "127.0.0.1",
        "--replSet", "courseCheck", "--oplogSize", "64", "--logpath", str(Path(directory)/"mongod.log"),
        "--logappend",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    uri = f"mongodb://127.0.0.1:{port}"
    try:
        with MongoClient(uri, directConnection=True, serverSelectionTimeoutMS=20000) as local:
            local.admin.command("ping")
            if initialize:
                local.admin.command("replSetInitiate", {"_id": "courseCheck", "members": [
                    {"_id": 0, "host": f"localhost:{port}"}]})
            for _ in range(150):
                if local.admin.command("hello").get("isWritablePrimary"):
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError("Temporary replica set did not elect a primary")
        client = connect("course_check", host=uri + "/?replicaSet=courseCheck", tz_aware=True)
        yield MongoRepository(client, client.course_check)
    finally:
        disconnect()
        process.terminate()
        process.wait(timeout=30)


def seed_and_verify(repository, app):
    repository.prepare()
    password = "Benchmark123!"
    hashed = hash_password(password)
    users = [dict(_id=new_id(), username=f"reviewer{i}", password=hashed,
                  role="admin" if i < 5 else "customer", phone="", createTime=now()) for i in range(7)]
    repository.transact(lambda data: data["users"].extend(users))
    api = app.test_client()
    tokens = []
    for user in users:
        result = api.post("/api/user/login", json={"username": user["username"], "password": password})
        assert result.status_code == 200
        tokens.append(result.json["data"]["token"])
    admin, owner, other = [{"Authorization": "Bearer " + tokens[i]} for i in (0, 5, 6)]
    contacts = {field: "Demo " + field for field in ORDER_FIELDS}
    result = api.post("/api/order", json=dict(contacts, customerId=users[5]["_id"]), headers=admin)
    assert result.status_code == 200
    oid = result.json["data"]["_id"]
    url = "/api/order/" + oid
    result = api.put(url, json=dict(contacts, receiverAddress="Updated address"), headers=admin)
    assert result.status_code == 200
    assert api.get(url, headers=owner).json["data"]["receiverAddress"] == "Updated address"
    assert api.post(url+"/tracking-nodes", json={"location": "Hub", "description": "Collected"}, headers=admin).status_code == 200
    for suffix in ("", "/tracking-nodes"):
        assert api.get(url+suffix, headers=owner).status_code == 200
        assert api.get(url+suffix, headers=other).status_code == 403
    assert api.delete(url, headers=admin).status_code == 200
    assert repository.database.trackingNodes.count_documents({"orderId": ObjectId(oid)}) == 0
    stamp = datetime.now(timezone.utc)
    orders = [dict(contacts, _id=ObjectId(), createTime=stamp, updateTime=stamp,
                   createUserId=ObjectId(users[0]["_id"]), customerId=ObjectId(users[5]["_id"]),
                   orderNo=f"BENCH{i:04d}", status="待揽收") for i in range(1000)]
    repository.database.orders.insert_many(orders)
    for offset in range(0, len(orders), 100):
        repository.database.trackingNodes.insert_many([
            dict(orderId=order["_id"], createTime=stamp, location="Hub", description=f"Event {i}",
                 operator=users[0]["username"]) for order in orders[offset:offset+100] for i in range(50)
        ])
    return tokens, str(orders[0]["_id"])


def p95(samples):
    return sorted(samples)[math.ceil(0.95 * len(samples)) - 1]


def workload(port, tokens, oid, channel):
    list_path = "/api/order/list?page=2&pageSize=10"

    def measure(token, paths, count, barrier=None):
        client = HTTPConnection("127.0.0.1", port, timeout=20)
        totals, servers = [], []
        try:
            for i in range(count + 1):  # discard one warm-up per session
                if barrier and i == 1:
                    barrier.wait(timeout=20)
                start = time.perf_counter()
                server_ms = 0
                for path in paths:
                    client.request("GET", path, headers={"Authorization": "Bearer " + token})
                    response = client.getresponse()
                    raw = response.read()
                    assert response.status == 200
                    server_ms += float(response.getheader("X-Benchmark-Ms"))
                    data = json.loads(raw)["data"]
                    if path == list_path:
                        assert data["total"] == 1000 and len(data["items"]) == 10
                    elif path.endswith("/tracking-nodes"):
                        assert len(data) == 50
                    else:
                        assert data["_id"] == oid
                if i:
                    totals.append((time.perf_counter()-start)*1000)
                    servers.append(server_ms)
        finally:
            client.close()
        return totals, servers

    single, server = measure(tokens[0], [list_path], 30)
    paths = ["/api/order/"+oid, "/api/order/"+oid+"/tracking-nodes"]
    paired, _ = measure(tokens[5], paths, 30)
    barrier = threading.Barrier(5)
    with ThreadPoolExecutor(max_workers=5) as pool:
        sessions = [pool.submit(measure, token, [list_path], 30, barrier) for token in tokens[:5]]
        simultaneous = [value for session in sessions for value in session.result()[0]]
    base = f"http://127.0.0.1:{port}"
    def render_times(page, url, selector, count):
        times = []
        page.add_init_script(f"""new MutationObserver((_, observer) => {{
            if (document.querySelectorAll({json.dumps(selector)}).length === {count}) {{
                observer.disconnect();
                requestAnimationFrame(() => requestAnimationFrame(t => window.benchmarkRenderedAt = t));
            }}
        }}).observe(document, {{childList: true, subtree: true}});""")
        for _ in range(31):
            page.goto(url, wait_until="commit")
            expect(page.locator(selector)).to_have_count(count)
            page.wait_for_function("Number.isFinite(window.benchmarkRenderedAt)")
            times.append(page.evaluate("window.benchmarkRenderedAt"))
        return times[1:]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel)
        page = browser.new_page()
        page.route("https://**/*", lambda route: route.abort())
        page.goto(base+"/login.html")
        page.evaluate("t => localStorage.setItem('token', t)", tokens[0])
        rendered = render_times(page, base+"/order-list.html", "#table tbody tr", 10)
        page.evaluate("t => localStorage.setItem('token', t)", tokens[5])
        tracking = render_times(page, base+"/order-detail.html?id="+oid, "#timeline li", 50)
        browser.close()
    return {"server_list_p95_ms": p95(server), "browser_list_p95_ms": p95(rendered),
            "browser_50_events_p95_ms": p95(tracking),
            "detail_and_50_events_p95_ms": p95(paired), "single_session_p95_ms": p95(single),
            "five_session_p95_ms": p95(simultaneous),
            "five_session_degradation_percent": 100*(p95(simultaneous)/p95(single)-1)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mongod", required=True)
    parser.add_argument("--channel", default=os.getenv("PLAYWRIGHT_CHANNEL"))
    args = parser.parse_args()
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory(prefix="logistics-benchmark-") as directory:
        port = free_port()
        with local_mongo(args.mongod, directory, port, True) as repository:
            # Only the fixture connection differs: loopback instead of Atlas TLS.
            with patch("backend.database.connect_database", return_value=repository):
                app = create_app({"STORAGE_BACKEND": "mongodb", "JWT_SECRET": "temporary-final-check-only-signing-key"})
            @app.before_request
            def start_timer():
                g.benchmark_start = time.perf_counter()

            @app.after_request
            def record_time(response):
                response.headers["X-Benchmark-Ms"] = str((time.perf_counter()-g.benchmark_start)*1000)
                return response

            tokens, oid = seed_and_verify(repository, app)
            server = create_server(app, host="127.0.0.1", port=0, threads=8)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            try:
                results = workload(int(server.effective_port), tokens, oid, args.channel)
            finally:
                server.task_dispatcher.shutdown()
                server.close()
                thread.join(timeout=5)
        # Reopen the same data directory after forcibly stopping the database.
        with local_mongo(args.mongod, directory, port, False) as recovered:
            assert recovered.database.orders.count_documents({}) == 1000
            assert recovered.database.trackingNodes.count_documents({}) == 50000
            assert len(recovered.tracking_nodes(oid)) == 50
        print(json.dumps({key: round(value, 2) for key, value in results.items()}, indent=2))
        print("PASS: real MongoDB workflow, 1,000 orders, 50,000 events, and database restart.")


if __name__ == "__main__":
    main()
