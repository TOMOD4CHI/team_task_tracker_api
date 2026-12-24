<img src="mysite/static/branding/logo.svg" alt="" width="72" height="72">

# Team Task Tracker

A REST API for teams that share projects, tasks and comments, with live updates over
WebSockets. Built with Django, Django REST Framework and Channels.

## Features

- **Projects and teams:** owners manage a project and its members; everyone else is kept out
- **Tasks and comments:** with filtering, search, ordering and pagination
- **Live updates:** members see task and comment changes as they happen
- **Accounts:** email verification, password reset and token login
- **Reliable writes:** safe retries, and overlapping edits don't undo each other
- **Hardened:** rate limits, a Content Security Policy, HTTPS and re-encoded image uploads

## Getting started

### With Docker

Starts the app with PostgreSQL, Redis and the two Go services. The server restarts when you edit the code.

```bash
docker compose up --build
```

Then create an admin account in a second terminal:

```bash
docker compose exec web python manage.py createsuperuser
```

`docker compose down` stops everything and keeps the data; adding `-v` deletes the data too.
On Linux, if your user id isn't 1000, start it with
`env UID=$(id -u) GID=$(id -g) docker compose up --build`.

### Without Docker

Needs Python 3.12 or newer. Uses SQLite and needs no other services.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Either way, the admin is at http://localhost:8000/admin/. Log in there with your email, and
you can also browse the API at http://localhost:8000/api/projects/.

### A first request

Register, and the verification email appears in the terminal (with Docker, on lines starting
with `mailer`):

```bash
curl localhost:8000/api/auth/register/ \
  -d username=ana -d email=ana@example.com -d password=correct-horse-9
```

Verify with the token from that email. The response contains a login token:

```bash
curl localhost:8000/api/auth/verify-email/ \
  -d token=TOKEN_FROM_EMAIL -d password=correct-horse-9
```

Use it to create a project:

```bash
curl localhost:8000/api/projects/ -H "Authorization: Token LOGIN_TOKEN" \
  -d title=Website -d description="Relaunch in spring"
```

### Tests

```bash
python manage.py test --parallel
```

With Docker, this runs them on PostgreSQL:

```bash
docker compose exec web python manage.py test --parallel
```

The Go services have their own tests, which need Go 1.27:

```bash
(cd mailer && go test ./...) && (cd live && go test ./...)
```

## Structure

- `mysite/` - settings, URLs, and code shared by the apps
- `users/` - accounts, login, email verification and passwords
- `projects/` - projects and their members
- `tasks/` - tasks and comments
- `notifications/` - live updates, sent directly or through the live service
- `idempotency/` - safe retries for create requests
- `outbox/` - hands emails to the email service
- `mailer/` - the email service, written in Go
- `live/` - the live updates service, written in Go
- `media/` - uploaded profile pictures, not in git

## Configuration

Settings come from environment variables or `.env`; `.env.example` describes each one.
Without `DEBUG=True` the app runs in production mode: it requires `SECRET_KEY` and
`ALLOWED_HOSTS`, redirects to HTTPS and uses secure cookies. Behind a reverse proxy,
set `NUM_PROXIES` too, or the HTTPS redirect will loop. Check a deployment with
`python manage.py check --deploy`.

Unless the live service is used, live updates need an ASGI server, such as
`daphne mysite.asgi:application`. When running
several processes, set `REDIS_URL` so they share live updates and rate limits; the API then
depends on Redis being up.

### Database

Development uses SQLite in `db.sqlite3` unless `DATABASE_URL` is set. Use PostgreSQL in
production:

```
DATABASE_URL=postgres://user:password@host:5432/tracker?sslmode=require
```

The database has to exist already; `python manage.py migrate` then creates the tables.
Switching does not copy existing data. Running the tests against PostgreSQL needs a user
that may create databases.

### Deploying with Docker

`compose.prod.yaml` runs everything on one server: the app, the two Go services, PostgreSQL,
Redis, and Caddy, which gets HTTPS certificates by itself and serves uploaded pictures. Point
your domain at the server, open ports 80 and 443, and fill in the settings:

```bash
cp .env.production.example .env.production
```

Start it, and run the same command again to deploy a new version. It updates the database
tables first, and the site is briefly unavailable while the app restarts:

```bash
docker compose --env-file .env.production -f compose.prod.yaml up -d --build
```

Create the first admin account:

```bash
docker compose --env-file .env.production -f compose.prod.yaml exec web python manage.py createsuperuser
```

To try it on your own machine first, set `DOMAIN=localhost` and accept the browser's warning
about the self-signed certificate.

- **More capacity:** add `--scale web=3` to the `up` command. `live` and `mailer` scale the
  same way.
- **Logs:** use `logs -f web` in place of `up -d --build`.
- **Database password:** `POSTGRES_PASSWORD` only applies when the database is first created.
- **Backups:** nothing is backed up for you. This saves the database; uploaded pictures are in
  the `media` volume:

```bash
docker compose --env-file .env.production -f compose.prod.yaml exec -T db pg_dump -U tracker tracker > backup.sql
```

### Deploying without Docker

Production needs at least `SECRET_KEY`, `ALLOWED_HOSTS`, `DATABASE_URL` and the `EMAIL_*`
settings, since users can't log in until they verify their email. Then, for every release:

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
daphne mysite.asgi:application
```

`collectstatic` is required: without it the admin and the browsable API fail in production.
The app then serves CSS and JavaScript itself, but not uploaded profile pictures. Have the
reverse proxy serve `media/` at `/media/`, as the `Caddyfile` does.

A Content Security Policy (`mysite/middleware.py`) lets browsers run only the project's own
script files. Pages that load scripts, styles or images from elsewhere need it extended.

## API

Send the token from logging in as `Authorization: Token <token>`. Users log in with
their email, including in the admin. List responses are paginated (`?page=2`, 20 per page).

| Endpoint | Methods | Notes |
| --- | --- | --- |
| `/api/auth/register/` | POST | `username`, `email`, `password`; emails a verification token |
| `/api/auth/verify-email/` | POST | `token` from the email, `password`; returns a login token |
| `/api/auth/verify-email/resend/` | POST | `email` |
| `/api/auth/password/reset/` | POST | `email`; emails a reset token |
| `/api/auth/password/reset/confirm/` | POST | `token` from the email, `new_password`; returns a login token |
| `/api/auth/password/change/` | POST | `current_password`, `new_password`; returns a new login token |
| `/api/auth/login/` | POST | `email`, `password`; returns a token |
| `/api/auth/logout/` | POST | revokes the token on every device |
| `/api/auth/me/` | GET, PUT, PATCH | own profile; email is read-only, `profile_picture` takes a PNG, JPEG or WebP up to 5 MB |
| `/api/projects/` | GET, POST | the creator becomes the owner |
| `/api/projects/{id}/` | GET, PUT, PATCH, DELETE | |
| `/api/projects/{id}/members/` | GET, POST | add with the verified `email` of a user and optional `role` |
| `/api/projects/{id}/members/{user_id}/` | PATCH, DELETE | change `role`, remove, or leave |
| `/api/tasks/` | GET, POST | tasks from all of your projects |
| `/api/tasks/{id}/` | GET, PUT, PATCH, DELETE | |
| `/api/tasks/{id}/comments/` | GET, POST | |
| `/api/tasks/{id}/comments/{comment_id}/` | GET, PUT, PATCH, DELETE | |

### Accounts and email

New users must verify their email before they can log in or be added to a project. Verifying
needs their password as well as the token, so that someone who receives an email about an
account they didn't create can't activate it by accident.

Without `EMAIL_HOST`, development prints emails to the console. Tokens last 24 hours and work
once. With `FRONTEND_URL` set, the emails link to `/verify-email#token=...` and
`/reset-password#token=...` on your frontend, which should ask for the password and call the
API.

#### The email service

With `EMAIL_SERVICE=True`, as in both Docker setups, requests don't wait for the mail server:

```
Django -> database (outbox) -> relay_outbox -> Redis stream -> mailer (Go) -> mail server
```

- Django saves the email together with the account, so neither exists without the other.
- `python manage.py relay_outbox` moves saved emails to the Redis stream `emails`.
- The mailer sends them over an encrypted connection. If that fails it tries again about once a
  minute until the email's token expires. Emails the mail server refuses for good are dropped
  and logged.

Several mailers can run at once. An email is sent twice only if a mailer crashes, or loses
Redis, right after sending it. The message format is versioned: Django writes it in
`outbox/emails.py`, and both test suites check it against `mailer/testdata/email.v1.json`. To
change it, update the mailer before Django.

Without Docker it is off by default, and Django sends emails itself. To use it, set
`EMAIL_SERVICE` and `REDIS_URL`, and run `relay_outbox` and the mailer next to the app. The
mailer reads `REDIS_URL`, `DEFAULT_FROM_EMAIL` and the other `EMAIL_*` settings from the
environment, not from `.env`. Have Redis save to disk, as in `compose.prod.yaml`, or a Redis
crash loses the emails waiting there.

A new password logs the user out everywhere else. Resetting it also verifies the email, so
the real owner of an address can take over an account someone else registered with it.

### Filtering, search and ordering

| Parameter | `/api/tasks/` | `/api/projects/` |
| --- | --- | --- |
| Filters | `project`, `responsible` (ids), `completed` (`true` or `false`) | |
| `search` | title, description | title, description |
| `ordering` | `title`, `completed`, `created_at`, `updated_at` | `title`, `created_at`, `updated_at` |

Parameters combine, and a leading `-` reverses the order. Without `ordering`, newest come
first. For example: `/api/tasks/?project=1&completed=false&search=login&ordering=-updated_at`

### Safe retries

To retry a create without risking a duplicate, send the same `Idempotency-Key` header
(any unique string, such as a UUID) each time. This works for projects, tasks and comments.

- A retry returns the existing record with a 201 and `Idempotency-Replayed: true`, or a 404
  if the record was deleted meanwhile.
- Reusing a key for a different request returns a 422. A rejected request doesn't use it up.
- Keys are private to each user and last 24 hours.

### Simultaneous changes

A PATCH only writes the fields it contains, so people editing different fields at the same
time keep each other's changes. For the same field, the last write wins. A request that
loses a race for something unique, such as a username, returns a 409.

### Live updates

Project members can follow task and comment changes over a WebSocket at
`/ws/projects/{id}/`. The token goes in the subprotocol list:

```js
const socket = new WebSocket(`wss://api.example.com/ws/projects/1/`, ['token', token])
socket.onmessage = ({ data }) => console.log(JSON.parse(data))
// { event: 'task.updated', data: { id: 7, title: 'Login', completed: true, ... } }
```

- Events are `created`, `updated` and `deleted`, for both `task` and `comment`.
- `data` matches the REST response, and comments also carry their `task` id. Deletions only
  carry ids. Deleting a task does not send an event for each of its comments.
- Only changes made through the API are sent, not those made in the admin.
- Missed events are not replayed, so reload over REST after reconnecting.
- The socket closes with code 4403 at the next event after the user logs out or leaves. After
  any other code, reconnect with a growing delay.

#### The live service

With `LIVE_SERVICE=True`, as in both Docker setups, a Go service handles the WebSockets:

```
Django -> Redis -> live (Go) -> clients
```

- **Address:** in production it stays the same, because Caddy forwards `/ws/`. In development
  with Docker, connect to `ws://localhost:8001/ws/projects/{id}/`.
- **Access:** when someone connects, the service requests the project from Django with their
  token. After that, each event carries the hashes of the tokens allowed to read it. The
  service never uses the database.
- **Missed events:** if it loses Redis, it closes every socket with code 1012, so clients
  reconnect and reload instead of showing old data.

The message format is versioned: Django writes it in `notifications/events.py`, and both test
suites check it against `live/testdata/event.v1.json`.

Without Docker it is off by default, and Django handles the WebSockets. To use it, set
`LIVE_SERVICE` and `REDIS_URL`, and run the service with `REDIS_URL` and `API_URL`, the address
of the Django app. It listens on port 8001. Have the reverse proxy forward `/ws/` to it with the
original `Host` and `X-Forwarded-For` headers, and keep `Sec-WebSocket-Protocol` out of its
logs, since it contains the token.

### Rate limits

| Requests | Limit |
| --- | --- |
| Login (API and admin), verifying an email and changing the password, together | 10 per minute per IP |
| Register | 20 per hour per IP |
| Requesting an email | 20 per hour per IP, 5 per hour per address |
| Other, signed in | 300 per minute per user |
| Other, anonymous | 60 per minute per IP |

Going over returns a 429 with a `Retry-After` header. The admin login page shows an error
instead.

### Permissions

Each project member is an `owner` or a `member`. Anyone else gets a 404.

| Action | Member | Owner |
| --- | --- | --- |
| Read everything in the project | yes | yes |
| Create and edit tasks, add comments | yes | yes |
| Edit a comment | own | own |
| Delete a comment | own | any |
| Delete tasks | no | yes |
| Edit or delete the project, manage members | no | yes |

- A project always keeps at least one owner.
- Tasks can only be assigned to project members and cannot move between projects.
- Tasks stay assigned to someone who leaves the project until they are reassigned.
