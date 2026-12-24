# DjangoRF

Minimal Django project for a team task tracker with a planned real-time update flow.

## Project

The app is built around users, projects, tasks, and notifications. The current goal is to keep the core backend small and focused while leaving room for authentication, permissions, filtering, and Channels-based updates.

## Structure

- `manage.py` - Django entry point
- `mysite/` - project settings, URL configuration, ASGI/WSGI setup
- `users/` - user-related models and views
- `projects/` - project and membership logic
- `tasks/` - task management logic
- `notifications/` - notification handling
- `media/` - uploaded files and media assets

## Roadmap

The roadmap for this project is to build:

- [x] define the data model and relationships
- [x] add authentication and authorization
- [x] build the DRF API (paginated)
- [ ] add filtering, search, and query optimization
- [ ] add throttling and basic security checks
- [ ] add one small real-time feature
- [ ] finish with tests and documentation

## Setup

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Run the tests with `python manage.py test --parallel`.

## API

Send the token from register or login as `Authorization: Token <token>`. Users log in with
their email, including in the admin. List responses are paginated (`?page=2`, 20 per page).

| Endpoint | Methods | Notes |
| --- | --- | --- |
| `/api/auth/register/` | POST | `username`, `email`, `password`; returns a token |
| `/api/auth/login/` | POST | `email`, `password`; returns a token |
| `/api/auth/logout/` | POST | revokes the token on every device |
| `/api/auth/me/` | GET, PUT, PATCH | own profile; email is read-only |
| `/api/projects/` | GET, POST | the creator becomes the owner |
| `/api/projects/{id}/` | GET, PUT, PATCH, DELETE | |
| `/api/projects/{id}/members/` | GET, POST | add with `email` and optional `role` |
| `/api/projects/{id}/members/{user_id}/` | PATCH, DELETE | change `role`, remove, or leave |
| `/api/tasks/` | GET, POST | tasks from all of your projects |
| `/api/tasks/{id}/` | GET, PUT, PATCH, DELETE | |
| `/api/tasks/{id}/comments/` | GET, POST | |
| `/api/tasks/{id}/comments/{comment_id}/` | GET, PUT, PATCH, DELETE | |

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
