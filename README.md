# HueTaste Backend

REST API for **HueTaste**, a context-aware food recommendation system for Hue City, Vietnam (graduation project). It serves an Android app for users and a React web app for administrators.

## Features

- **Authentication:** register, login, Google sign-in, JWT access and refresh tokens, password reset with an emailed 6-digit code, `user` and `admin` roles.
- **Recommendations** (`POST /api/v1/goi-y`): ranks dishes and restaurants by time of day, weather, Vietnamese lunar calendar, location, budget, diet and preferences, and explains each suggestion. Weighted content-based scoring with context rules.
- **Dish recognition** from photos (Gemini vision).
- **Chatbot** that looks up dishes and restaurants in the database through Gemini function calling.
- **Data pipeline:** collects dishes and restaurants with Groq/Gemini, verifies them against Wikipedia and Google Maps results (Serper), prevents duplicates and runs on a schedule.
- **User features:** search, favorites, ratings, daily meal needs, image upload, notifications and reports.
- **Admin:** user management, dish categories, report handling, statistics and manual data collection.

## Tech stack

Python 3.13, FastAPI, SQLAlchemy 2.0, Alembic, MySQL 8, Pydantic, PyJWT, bcrypt, APScheduler, HTTPX, pytest.

## Testing

177 test cases cover the API endpoints and services: authentication, recommendations, reports, data collection, image scan, chatbot, uploads and more.

```powershell
.venv\Scripts\python -m pytest
```

- API tests use FastAPI `TestClient`.
- Each test that needs a database gets a fresh in-memory SQLite database, so MySQL is not required.
- External services (LLMs, image download, email) are replaced with `monkeypatch`.
- Limitation: SQLite does not catch MySQL-specific problems. Run migrations against MySQL after changing the schema.

## Getting started

Requirements: Python 3.13 and MySQL 8. Commands are for Windows PowerShell.

1. Create a virtual environment and install dependencies.

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

2. Create the database.

   ```sql
   CREATE DATABASE huetaste CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   ```

3. Copy the example configuration, then set `DATABASE_URL` and a long random `SECRET_KEY` in `.env`.

   ```powershell
   Copy-Item .env.example .env
   ```

4. Create the tables and the first admin account (replace the email and password).

   ```powershell
   .venv\Scripts\python -m alembic upgrade head
   .venv\Scripts\python -m scripts.create_admin --email <email> --password <password> --name "Admin"
   ```

5. Start the server.

   ```powershell
   .venv\Scripts\python -m uvicorn app.main:app --reload
   ```

Interactive API docs: <http://localhost:8000/docs>

### Optional services

| Setting in `.env` | Used for |
|---|---|
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Data pipeline |
| `GEMINI_API_KEY` | Dish recognition and chatbot |
| `SERPER_API_KEY` | Restaurant, image and nutrition source search |
| `GOOGLE_CLIENT_ID` | Google sign-in |
| `SMTP_*` | Sending email (without `SMTP_HOST`, emails are printed to the console) |

Weather data comes from [Open-Meteo](https://open-meteo.com/) and needs no key.

### Data collection

These commands call external APIs and use their quota.

```powershell
.venv\Scripts\python -m scripts.thu_thap_du_lieu --mon-an --so-mon 20
.venv\Scripts\python -m scripts.thu_thap_du_lieu --dia-diem
```

`python -m scripts.worker` runs the same pipeline on the schedule set in `.env`.
Each scheduled dish collection, restaurant collection and nutrition run has a 10-minute limit. Committed results are kept when the run reaches its deadline.

The worker also checks active dishes for nutrition data. With `SERPER_API_KEY` set, the default schedule is 04:00 Vietnam time (`LICH_DINH_DUONG`) and the default batch size is 20 (`DINH_DUONG_SO_MON`). Set `LICH_DINH_DUONG=` to disable scheduling. After applying migration `0012`, run a batch on demand with:

```powershell
.venv\Scripts\python -m scripts.bo_sung_dinh_duong --so-mon 20
```

Each batch skips dishes that already have sourced data. Dishes without a qualifying source are eligible again after seven days. A Serper search error stops the current batch, so the failed dish can be retried on the next run.

## Project structure

```
app/
  api/            routes and dependencies
  core/           configuration, security, errors, constants
  db/             database session
  models/         SQLAlchemy models
  schemas/        Pydantic request and response models
  repositories/   database queries
  services/       business logic and external services
alembic/          database migrations
scripts/          admin creation, data collection, worker
tests/            pytest suite
claude/           architecture notes and coding rules (Vietnamese)
```

Request flow: `endpoint -> service -> repository -> model`.

This project was developed with AI assistance. The rules shared with the AI tools are in [`CLAUDE.md`](CLAUDE.md) and [`claude/`](claude/README.md).
