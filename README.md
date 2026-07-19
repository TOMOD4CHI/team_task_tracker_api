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

- define the data model and relationships
- add authentication and authorization
- build the DRF API
- add filtering, search, pagination, and query optimization
- add throttling and basic security checks
- add one small real-time feature
- finish with tests and documentation

## Setup

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```