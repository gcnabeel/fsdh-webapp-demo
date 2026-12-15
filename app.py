"""FSDH web app hosting demo: no database, no external services.

Every link on the page is relative, so it works whether or not the portal
proxy strips the /app/<workspace>/ prefix (URL rewriting on or off).
"""
import ipaddress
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
    # Set by the FSDH portal on every web app.
    "FSDH_WORKSPACE", "FSDH_APP_PATH",
    # Set by the portal's "Sync database variables" button (PGPASSWORD is never shown).
    "PGHOST", "PGPORT", "PGDATABASE", "PGUSER",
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
<a href="health">health</a> · <a href="echo?x=1">echo</a> · <a href="db">database test</a> · <a href="static/style.css">stylesheet</a></p>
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


# ---------------------------------------------------------------------------
# /db: can the web app reach the workspace Postgres server over the VNet?
# Settings: PGHOST, PGUSER, PGPASSWORD, PGDATABASE (default fsdh).
# ---------------------------------------------------------------------------
PG_PORT = 5432


def run_db_checks(new_note=None):
    """Runs the checks in order and stops at the first failure.
    Returns (steps, rows, info, tables): steps are (check, ok, detail), rows are demo_items rows,
    info is what the server reports about the connection, tables is (schema, table, row count)."""
    steps, rows, info, tables = [], [], [], []
    host = os.environ.get("PGHOST", "").strip()
    user = os.environ.get("PGUSER", "").strip()
    password = os.environ.get("PGPASSWORD", "")
    dbname = os.environ.get("PGDATABASE", "").strip() or "fsdh"

    missing = [n for n, v in (("PGHOST", host), ("PGUSER", user), ("PGPASSWORD", password)) if not v]
    if missing:
        steps.append(("Settings", False, "Not set: " + ", ".join(missing)))
        return steps, rows, info, tables
    if password.startswith("@Microsoft.KeyVault"):
        steps.append(("Settings", False, "PGPASSWORD is still a Key Vault reference: App Service could not "
                      "resolve it (check the web app identity's access to the Key Vault, and the network path to it)"))
        return steps, rows, info, tables
    steps.append(("Settings", True, f"host {host}, user {user}, database {dbname}, password set"))

    # 1. DNS
    try:
        ips = sorted({ai[4][0] for ai in socket.getaddrinfo(host, PG_PORT, proto=socket.IPPROTO_TCP)})
    except OSError as e:
        steps.append(("DNS", False, f"{host} does not resolve: {e}"))
        return steps, rows, info, tables
    # Protected B servers live in the VNet and must resolve to a private address. Unclassified servers
    # are public (firewall allows Azure services), so a public address is expected there.
    private = all(ipaddress.ip_address(ip).is_private for ip in ips)
    steps.append(("DNS", True, f"{host} resolves to {', '.join(ips)}"
                  + (" (private address)" if private else
                     " (public address: expected for unclassified; on Protected B it must be private)")))

    # 2. Network: TCP to 5432 over the VNet integration.
    try:
        socket.create_connection((host, PG_PORT), timeout=5).close()
        steps.append(("Network", True, f"TCP connection to port {PG_PORT} opened"))
    except OSError as e:
        steps.append(("Network", False, f"No TCP connection to port {PG_PORT}: {e} (Postgres firewall, VNet integration, NSG or route)"))
        return steps, rows, info, tables

    # 3. Login over SSL.
    try:
        import psycopg
        conn = psycopg.connect(host=host, port=PG_PORT, dbname=dbname, user=user, password=password,
                               sslmode="require", connect_timeout=10, autocommit=True)
    except Exception as e:  # noqa: BLE001 - show any driver error on the page
        steps.append(("Login", False, str(e).strip()))
        return steps, rows, info, tables

    with conn:
        version = conn.execute("show server_version").fetchone()[0]
        ssl = conn.execute("select ssl, version from pg_stat_ssl where pid = pg_backend_pid()").fetchone()
        steps.append(("Login", True, f"Signed in as {user} to {dbname}, PostgreSQL {version}, "
                      + (f"SSL {ssl[1]}" if ssl and ssl[0] else "no SSL")))

        # What the server sees: its own address and the web app's address prove which network path was used.
        srv = conn.execute("select host(inet_server_addr()), host(inet_client_addr()), current_database(), "
                           "current_user, now()").fetchone()
        info = [
            ("Server address (as Postgres sees it)", srv[0] or "unknown"),
            ("Web app address (as Postgres sees it)", srv[1] or "unknown"),
            ("Database", srv[2]),
            ("Signed in as", srv[3]),
            ("PostgreSQL version", version),
            ("SSL", f"{ssl[1]}" if ssl and ssl[0] else "off"),
            ("Server time (UTC)", srv[4].astimezone(timezone.utc).isoformat(timespec="seconds")),
        ]

        # 4. Data: create the demo table if needed, write a row, read the rows back.
        try:
            conn.execute("""create table if not exists demo_items (
                id serial primary key,
                note text not null,
                added_by text,
                created_at timestamptz not null default now())""")
            added_by = request.headers.get("Dh-User", "") or "unknown"
            if new_note:
                conn.execute("insert into demo_items (note, added_by) values (%s, %s)", (new_note[:500], added_by))
            elif conn.execute("select count(*) from demo_items").fetchone()[0] == 0:
                conn.execute("insert into demo_items (note, added_by) values (%s, %s)",
                             ("First row, added by the FSDH web app demo", added_by))
            rows = conn.execute("select id, note, added_by, created_at from demo_items "
                                "order by id desc limit 20").fetchall()
            total = conn.execute("select count(*) from demo_items").fetchone()[0]
            steps.append(("Data", True, f"Table demo_items: {total} row(s), showing the latest {len(rows)}"))
        except Exception as e:  # noqa: BLE001
            steps.append(("Data", False, str(e).strip()))

        # Schemas and tables in the database, with exact row counts (first 50 tables).
        try:
            from psycopg import sql
            listed = conn.execute("""select table_schema, table_name from information_schema.tables
                where table_type = 'BASE TABLE'
                  and table_schema not in ('pg_catalog', 'information_schema')
                  and table_schema not like 'pg\\_%'
                order by table_schema, table_name limit 50""").fetchall()
            for schema, name in listed:
                count = conn.execute(sql.SQL("select count(*) from {}.{}").format(
                    sql.Identifier(schema), sql.Identifier(name))).fetchone()[0]
                tables.append((schema, name, count))
        except Exception as e:  # noqa: BLE001
            tables.append(("(error)", str(e).strip(), ""))
    return steps, rows, info, tables


@app.route("/db", methods=["GET", "POST"])
def db():
    note = request.form.get("note", "").strip() if request.method == "POST" else None
    steps, rows, info, tables = run_db_checks(note)
    passed = bool(steps) and all(ok for _, ok, _ in steps) and steps[-1][0] == "Data"
    step_html = "".join(
        f"<tr><th>{'✅' if ok else '❌'} {escape(name)}</th><td><code>{escape(detail)}</code></td></tr>"
        for name, ok, detail in steps)
    row_html = "".join(
        f"<tr><td>{r[0]}</td><td>{escape(r[1])}</td><td>{escape(r[2] or '')}</td>"
        f"<td>{escape(r[3].isoformat(timespec='seconds'))}</td></tr>" for r in rows)
    data_html = (f"""<h2>Rows in demo_items</h2>
<table><tr><th>id</th><th>note</th><th>added by</th><th>created (UTC)</th></tr>{row_html}</table>
<form method="post" action="db"><input name="note" value="test row" maxlength="500"> <button>Add a row</button></form>"""
                 if passed else "")
    info_html = f"<h2>What the app sees in the database</h2>{table(info)}" if info else ""
    tables_html = ("<h2>Tables in the database</h2><table><tr><th>schema</th><th>table</th><th>rows</th></tr>"
                   + "".join(f"<tr><td>{escape(a)}</td><td>{escape(b)}</td><td>{c}</td></tr>" for a, b, c in tables)
                   + "</table>") if tables else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>FSDH web app demo: database test</title>
<link rel="stylesheet" href="static/style.css">
</head><body>
<h1>Database test: {'passed' if passed else 'failed'}</h1>
<p><a href="./">Back to the home page</a></p>
<h2>Checks</h2><table>{step_html}</table>
{info_html}
{tables_html}
{data_html}
</body></html>"""
