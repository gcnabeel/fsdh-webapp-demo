# FSDH web app demo

A minimal Flask app for testing web app hosting on the Federal Science DataHub (FSDH). The home page needs no database and no outside services, so it only tests hosting and the portal proxy. The optional `/db` page tests the connection to the workspace PostgreSQL server.

The home page shows what the app sees: the request path, proxy headers (`X-Forwarded-*`), the App Service settings and any mounted workspace storage. It also has a health endpoint and a form post, so you can check that every kind of request gets through the proxy.

| Path | What it does |
| --- | --- |
| `/` | Diagnostic page |
| `/health` | `{"status": "ok"}` |
| `/echo` | Echoes the query string (GET) or the form fields (POST) as JSON |
| `/db` | PostgreSQL connection test (optional, see below) |
| `/static/style.css` | Static file |

All links are relative, so they work under the portal's `/app/<workspace>/` prefix.

## 1. Publish the image

App Service can't build images, so GitHub builds this one.

1. Push this repo to GitHub, on the `main` branch.
2. The **Build and push image to GHCR** workflow publishes `ghcr.io/<owner>/<repo>:latest`.
3. In GitHub, open **Packages**, then the package, then **Package settings**, and check that its visibility is **Public**. If it's private, App Service can't pull it.
4. In `docker-compose.yml`, replace `OWNER` with your GitHub user name in lowercase. If you renamed the repo, change `fsdh-webapp-demo` too. Then commit.

## 2. Deploy on FSDH

1. Add the **Web App** tool to the workspace and wait for it to deploy.
2. On the web app page, open **Configure** and select **Docker compose**:
   - **Repository URL**: `https://github.com/<owner>/<repo>.git`
   - **Repository privacy**: Public
   - **Path**: `docker-compose.yml`
3. On the web app page, check that **URL rewriting** is on. It's a toggle under **Configure**.
4. Optional: under **Environment variables**, add `DEMO-MESSAGE` with any text. It shows on the home page and proves the settings reach the container. The app listens on both 80 and 3838, the port the App Service is created with (`WEBSITES_PORT=3838`), so no port setting is needed.
5. Save, then **Start** (or **Restart**) the web app. The first start takes a few minutes while the image is pulled.
6. Open the **Proxy URL**.

### If URL rewriting is off

The proxy then sends the full path, for example `/app/ABC1/health`. Add the environment variable `BASE-PATH` = `/app/<WORKSPACE ACRONYM>` and the app removes the prefix itself.

## What a successful test shows

- The page loads through the proxy URL, so the portal can reach the web app. On Protected B, outside dev, that means through its private endpoint.
- **health**, **echo** and the stylesheet load, so relative paths work through the proxy.
- **Send** returns your form data, so POST requests work.
- The `DEMO-MESSAGE` text shows, so environment variables reach the container.
- **Storage mounts found** lists `/datahub-blob` or `/datahub-fs` if the workspace storage is mounted into the container. With a Docker Compose deployment it is often `none`, which is expected.

## Database test (`/db`)

Checks that the web app can reach the workspace PostgreSQL server over the private network, then writes and reads a row. Each check stops the test if it fails, so the first ❌ shows where the problem is:

| Check | Passes when | If it fails |
| --- | --- | --- |
| Settings | `PGHOST`, `PGUSER` and `PGPASSWORD` are set and the password is resolved | Add the settings; an unresolved Key Vault reference means the web app can't read the Key Vault |
| DNS | The server name resolves to a private address | The Postgres private DNS zone isn't linked to the web app's VNet |
| Network | Port 5432 opens | VNet integration, NSG or route problem |
| Login | Sign-in over SSL works | Wrong user or password |
| Data | The `demo_items` table is created (if needed), written and read | Database permissions |

Settings, under the workspace's **Environment variables** or on the App Service:

- `PGHOST`: the server name, for example `fsdh-proj-abc1-psql-pre.postgres.database.azure.com` (Key Vault secret `datahub-psql-server`)
- `PGUSER`: `fsdhadmin`
- `PGDATABASE`: optional, defaults to `fsdh`
- `PGPASSWORD`: the admin password (Key Vault secret `datahub-psql-password`). If you can't read the Key Vault, add it as an application setting on the App Service in the Azure portal with the value `@Microsoft.KeyVault(VaultName=<workspace key vault>;SecretName=datahub-psql-password)`. That also tests the web app's private access to the Key Vault.

Restart the web app after changing the settings, then open `db` from the home page. The page lists the latest rows and has a form to add one; rows record the portal user from the `dh-user` header.

## Run locally

```bash
pip install -r requirements.txt
flask --app app run --port 8000
```

Or with Docker:

```bash
docker build -t fsdh-webapp-demo .
docker run --rm -p 8000:80 fsdh-webapp-demo
```

Then open http://localhost:8000.
