"""FSDH web app hosting demo: no database, no external services.

Every link on the page is relative, so it works whether or not the portal
proxy strips the /app/<workspace>/ prefix (URL rewriting on or off).
"""
import os
import platform
import socket
from datetime import datetime, timezone
from html import escape

from flask import Flask, jsonify, request

app = Flask(__name__)


class StripBasePath:
    """If BASE_PATH is set (e.g. /app/ABC1) and URL rewriting is off, the proxy
    sends the full path. Move the prefix into SCRIPT_NAME so routes still match."""

    def __init__(self, wsgi_app, base_path):
        self.wsgi_app = wsgi_app
        self.base_path = base_path.rstrip("/")

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if self.base_path and (path == self.base_path or path.startswith(self.base_path + "/")):
            environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + self.base_path
            environ["PATH_INFO"] = path[len(self.base_path):] or "/"
        return self.wsgi_app(environ, start_response)


app.wsgi_app = StripBasePath(app.wsgi_app, os.environ.get("BASE-PATH") or os.environ.get("BASE_PATH", ""))
STARTED = datetime.now(timezone.utc)

# Every request header is shown. Headers that carry credentials or session data
# show only their length, so the page is safe to screenshot.
HIDDEN_HEADER_PREFIXES = ("cookie", "authorization", "proxy-authorization", "x-ms-token-",
                          "x-ms-client-principal", "x-arr-clientcert")


def header_rows():
    rows = []
    for name, value in sorted(request.headers.items(), key=lambda h: h[0].lower()):
        if name.lower().startswith(HIDDEN_HEADER_PREFIXES) and name.lower() != "x-ms-client-principal-name":
            value = f"(hidden, {len(value)} characters)"
        rows.append((name, value))
    return rows


# App Service settings that are safe to show (no secrets).
SHOWN_SETTINGS = [
    "WEBSITE_SITE_NAME", "WEBSITE_HOSTNAME", "WEBSITES_PORT",
    "WEBSITE_INSTANCE_ID", "DEMO-MESSAGE", "DEMO_MESSAGE", "BASE-PATH", "BASE_PATH",
]


def table(rows):
    body = "".join(
        f"<tr><th>{escape(k)}</th><td><code>{escape(v)}</code></td></tr>" for k, v in rows
    )
    return f"<table>{body}</table>"


@app.get("/")
def home():
    message = os.environ.get("DEMO-MESSAGE") or os.environ.get("DEMO_MESSAGE") or "Hello from FSDH!"
    request_rows = [
        ("Path seen by the app", request.path),
        ("Full URL seen by the app", request.url),
    ] + header_rows()
    server_rows = [
        ("Container hostname", socket.gethostname()),
        ("Python", platform.python_version()),
        ("Started (UTC)", STARTED.isoformat(timespec="seconds")),
    ] + [(k, os.environ[k]) for k in SHOWN_SETTINGS if k in os.environ]
    mounts = [p for p in ("/datahub-blob", "/datahub-fs") if os.path.isdir(p)]
    server_rows.append(("Storage mounts found", ", ".join(mounts) or "none"))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>FSDH web app demo</title>
<link rel="stylesheet" href="static/style.css">
</head><body>
<h1>It works</h1>
<p class="msg">{escape(message)}</p>
<p>Relative links (they test the proxy path handling):
<a href="health">health</a> · <a href="echo?x=1">echo</a> · <a href="static/style.css">stylesheet</a></p>
<h2>Request</h2>{table(request_rows)}
<h2>Server</h2>{table(server_rows)}
<h2>Form post</h2>
<form method="post" action="echo"><input name="text" value="test"> <button>Send</button></form>
</body></html>"""


@app.get("/health")
def health():
    return jsonify(status="ok", time=datetime.now(timezone.utc).isoformat(timespec="seconds"))


@app.route("/echo", methods=["GET", "POST"])
def echo():
    return jsonify(method=request.method, path=request.path,
                   args=request.args.to_dict(), form=request.form.to_dict())
