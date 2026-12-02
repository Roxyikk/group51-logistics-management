import os
from waitress import serve
from backend.app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5001"))
    print(f"Open http://127.0.0.1:{port}", flush=True)
    serve(app, host="127.0.0.1", port=port, threads=8)
