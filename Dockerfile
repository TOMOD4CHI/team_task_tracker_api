FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Before the code, so that changing code doesn't reinstall everything.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# The key only satisfies the settings; collectstatic doesn't use it.
RUN SECRET_KEY=build-only python manage.py collectstatic --noinput

# Runs without root, which only needs to write uploaded pictures.
RUN useradd --no-create-home app && install -d -o app -g app media
USER app

EXPOSE 8000
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "mysite.asgi:application"]
