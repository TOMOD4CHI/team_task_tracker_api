# DjangoRF

Minimal Django project for a team task tracker with a real-time update flow.

## Project

The app is built around users, projects, tasks, and notifications. The current goal is to keep the core backend small and focused while leaving room for authentication, permissions, filtering, and Channels-based updates.

## Structure

- `manage.py` - Django entry point
- `mysite/` - project settings, URL configuration, ASGI/WSGI setup
- `users/` - user-related models and views
- `projects/` - project and membership logic
- `tasks/` - task management logic
- `notifications/` - notification handling
- `idempotency/` - safe retries for create requests
- `media/` - uploaded files and media assets

## Roadmap

The roadmap for this project is to build:

- [x] define the data model and relationships
- [x] add authentication and authorization
- [x] build the DRF API (paginated)
- [x] add filtering, search, and query optimization
- [x] add throttling and basic security checks
- [x] add one small real-time feature
- [ ] finish with tests and documentation

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
```

Run the tests with `python manage.py test --parallel`.

## Configuration

Settings come from environment variables or `.env`; `.env.example` describes each one.
Without `DEBUG=True` the app runs in production mode: it requires `SECRET_KEY` and
`ALLOWED_HOSTS`, redirects to HTTPS and uses secure cookies. Behind a reverse proxy,
set `NUM_PROXIES` too, or the HTTPS redirect will loop. Check a deployment with
`python manage.py check --deploy`.

Live updates need an ASGI server, such as `daphne mysite.asgi:application`. When running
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

### Deploying

Run these for every release, with the production settings in place:

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
daphne mysite.asgi:application
```

`collectstatic` is required: without it the admin and the browsable API fail in production.
The app then serves CSS and JavaScript itself, but not uploaded profile pictures. Have the
reverse proxy serve `media/` at `/media/`, for example with nginx:

```nginx
location /media/ {
    alias /path/to/project/media/;
    add_header X-Content-Type-Options nosniff;
}
```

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
- The socket closes with code 4403 at the next event after the user logs out or leaves.

### Rate limits

| Requests | Limit |
| --- | --- |
| Login (API and admin), verifying an email and changing the password, together | 10 per minute per IP |
| Register | 20 per hour per IP |
| Requesting an email | 20 per hour per IP, 5 per hour per address |
| Other, signed in | 300 per minute per user |
| Other, anonymous | 60 per minute per IP |

Going over returns a 429 with a `Retry-After` header. The admin login
page shows an error instead.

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
