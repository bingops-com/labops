from test_server import app
import json
from pathlib import Path
import tempfile

with tempfile.TemporaryDirectory(prefix="images-browser-") as directory:
    store = app.Store(directory, "http://127.0.0.1")
    server = app.Server(("127.0.0.1", 0), store)
    store.origin = "http://127.0.0.1:" + str(server.server_address[1])
    print(json.dumps({"origin": store.origin}), flush=True)
    server.serve_forever()
