"""The HTTP side: who may do what, and how often."""

import logging
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import BackgroundTasks, Cookie, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from psycopg import Connection
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import AfterValidator, BaseModel, Field

from viva import accounts, projects
from viva.database import allowed
from viva.interview.interviewer import MAX_ANSWER
from viva.interviews import Interviews, Refused
from viva.llm.client import Call, HttpModel, Model, ModelError
from viva.search.meaning import Meaning
from viva.settings import Settings
from viva.sources.files import MAX_ZIP_BYTES, read_github, read_zip

log = logging.getLogger(__name__)
COOKIE = "viva_login"
HOUR = 3600


def _email(text: str) -> str:
    text = text.strip().lower()
    name, at, host = text.partition("@")
    if not (name and at and "." in host) or any(c.isspace() for c in text) or "@" in host:
        raise ValueError("That isn't an email address")
    return text


class Account(BaseModel):
    email: Annotated[str, Field(max_length=254), AfterValidator(_email)]
    password: str = Field(min_length=10, max_length=200)


class GithubProject(BaseModel):
    link: str = Field(max_length=300)


class NewInterview(BaseModel):
    length: int = Field(6, ge=1, le=20)


class Answer(BaseModel):
    position: int
    text: str = Field(max_length=MAX_ANSWER)


def create_app(
    settings: Settings, pool: ConnectionPool, model: Model | None = None, meaning: projects.Meanings | None = None
) -> FastAPI:
    """`model` and `meaning` replace the real ones, for tests."""
    if not meaning and settings.meaning_folder:
        meaning = Meaning(Path(settings.meaning_folder))
    library = projects.Library(pool, meaning)

    def model_for(user_id: str) -> Model:
        with pool.connection() as db:
            used = db.execute(
                "SELECT count(*) AS n FROM model_calls WHERE user_id = %s AND created_at > now() - interval '1 day'",
                (user_id,),
            ).fetchone()["n"]
        if used >= settings.calls_per_day:
            raise Refused("You used up today's questions. They come back tomorrow.", 429)
        if model:
            return model
        if not settings.model_url:
            raise ModelError("No language model is set up (VIVA_MODEL_URL)")

        def record(call: Call) -> None:
            with pool.connection() as db:
                db.execute(
                    "INSERT INTO model_calls (user_id, purpose, model, tokens_in, tokens_out, seconds, ok) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (user_id, call.purpose, call.model, call.tokens_in, call.tokens_out, call.seconds, call.ok),
                )

        return HttpModel(settings.model_url, settings.model_name, settings.model_key, record=record)

    interviews = Interviews(pool, library, model_for)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        projects.give_up_on_old_ones(pool)
        yield

    app = FastAPI(title="Viva", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    # ---- Protection ----

    @app.middleware("http")
    async def protect(request: Request, call_next: Callable) -> Response:
        # A browser says which website a request comes from. Others may not use somebody's login
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin and origin != settings.website:
            return JSONResponse({"detail": "Not from this website"}, 403)
        length = request.headers.get("content-length", "")
        if request.method == "POST" and (not length.isdigit() or int(length) > MAX_ZIP_BYTES + 10_000):
            return JSONResponse({"detail": "That's too big."}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Refused)
    async def refused(_: Request, error: Refused) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, error.status)

    @app.exception_handler(ModelError)
    async def model_failed(_: Request, error: ModelError) -> JSONResponse:
        log.error("language model: %s", error)
        return JSONResponse({"detail": "The interviewer can't think right now. Try again in a minute."}, 503)

    @app.exception_handler(PoolTimeout)
    async def busy(_: Request, error: PoolTimeout) -> JSONResponse:
        log.error("no free database connection: %s", error)
        return JSONResponse({"detail": "Too many people at once. Try again in a moment."}, 503)

    def database() -> Iterator[Connection]:
        with pool.connection() as db:
            yield db

    Db = Annotated[Connection, Depends(database, scope="function")]

    def person(viva_login: Annotated[str | None, Cookie()] = None) -> dict:
        with pool.connection() as db:
            user = accounts.who(db, viva_login) if viva_login else None
        if not user:
            raise HTTPException(401, "Please log in.")
        return user

    Me = Annotated[dict, Depends(person)]

    def limit(key: str, most: int, seconds: int, message: str) -> None:
        with pool.connection() as db:
            if not allowed(db, key, most, seconds):
                raise Refused(message, 429)

    # ---- Accounts ----

    def _log_in(db: Connection, response: Response, user_id: str) -> None:
        response.set_cookie(
            COOKIE,
            accounts.log_in(db, user_id),
            max_age=accounts.DAYS * 86400,
            httponly=True,
            samesite="lax",
            secure=settings.secure_cookies,
        )

    def _address(request: Request) -> str:
        return request.client.host if request.client else "?"

    @app.post("/api/register", status_code=201)
    def register(body: Account, request: Request, response: Response) -> dict:
        limit(f"register/{_address(request)}", 10, HOUR, "Too many new accounts from here. Try again in an hour.")
        with pool.connection() as db:
            user_id = accounts.register(db, body.email, body.password)
            if not user_id:
                raise HTTPException(409, "There is an account with this email already.")
            _log_in(db, response, user_id)
        return {"email": body.email}

    @app.post("/api/login")
    def login(body: Account, request: Request, response: Response) -> dict:
        late = "Too many tries. Wait 15 minutes."
        limit(f"login/{body.email}", 10, HOUR // 4, late)
        limit(f"login/{_address(request)}", 50, HOUR // 4, late)
        with pool.connection() as db:
            user_id = accounts.check(db, body.email, body.password)
            if not user_id:
                raise HTTPException(401, "Wrong email or password.")
            _log_in(db, response, user_id)
        return {"email": body.email}

    @app.post("/api/logout")
    def logout(db: Db, response: Response, viva_login: Annotated[str | None, Cookie()] = None) -> dict:
        if viva_login:
            accounts.log_out(db, viva_login)
        response.delete_cookie(COOKIE)
        return {}

    @app.get("/api/me")
    def me(user: Me) -> dict:
        return {"email": user["email"]}

    # ---- Projects ----

    FIELDS = "id::text, name, status, problem, files, secrets, created_at"

    def _new_project(user: dict, name: str) -> str:
        limit(f"project/{user['id']}", 20, HOUR, "That's a lot of projects. Try again in an hour.")
        with pool.connection() as db:
            # Lock the person, so that two uploads at once can't both take the last free place
            db.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user["id"],))
            count = db.execute("SELECT count(*) AS n FROM projects WHERE user_id = %s", (user["id"],)).fetchone()["n"]
            if count >= settings.projects_per_person:
                raise Refused(f"You can have {settings.projects_per_person} projects. Delete one first.")
            row = db.execute(
                "INSERT INTO projects (user_id, name) VALUES (%s, %s) RETURNING id::text", (user["id"], name[:100])
            ).fetchone()
        return row["id"]

    @app.post("/api/projects/github", status_code=202)
    def add_from_github(body: GithubProject, user: Me, later: BackgroundTasks) -> dict:
        name = body.link.strip().rstrip("/").removesuffix(".git").rsplit("/", 1)[-1] or "Project"
        project_id = _new_project(user, name)
        later.add_task(projects.read, pool, project_id, lambda: read_github(body.link), meaning)
        return {"id": project_id}

    @app.post("/api/projects/zip", status_code=202)
    def add_from_zip(file: UploadFile, user: Me, later: BackgroundTasks) -> dict:
        data = file.file.read(MAX_ZIP_BYTES + 1)
        if len(data) > MAX_ZIP_BYTES:
            raise HTTPException(413, "That's too big.")
        project_id = _new_project(user, (file.filename or "Project").removesuffix(".zip"))
        later.add_task(projects.read, pool, project_id, lambda: read_zip(data), meaning)
        return {"id": project_id}

    @app.get("/api/projects")
    def my_projects(user: Me, db: Db) -> list[dict]:
        return db.execute(
            f"SELECT {FIELDS} FROM projects WHERE user_id = %s ORDER BY created_at DESC",  # noqa: S608 - no input
            (user["id"],),
        ).fetchall()

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: UUID, user: Me, db: Db) -> dict:
        db.execute("DELETE FROM projects WHERE id = %s AND user_id = %s", (project_id, user["id"]))
        return {}

    # ---- Interviews ----

    @app.post("/api/projects/{project_id}/interviews", status_code=201)
    def start(project_id: UUID, body: NewInterview, user: Me) -> dict:
        return {"id": interviews.start(user["id"], str(project_id), body.length)}

    @app.get("/api/interviews")
    def my_interviews(user: Me) -> list[dict]:
        return interviews.all(user["id"])

    @app.get("/api/interviews/{interview_id}")
    def show(interview_id: UUID, user: Me) -> dict:
        return interviews.show(user["id"], str(interview_id))

    @app.post("/api/interviews/{interview_id}/next")
    def next_question(interview_id: UUID, user: Me) -> dict:
        interviews.next(user["id"], str(interview_id))
        return interviews.show(user["id"], str(interview_id))

    @app.post("/api/interviews/{interview_id}/answer")
    def answer(interview_id: UUID, body: Answer, user: Me) -> dict:
        interviews.answer(user["id"], str(interview_id), body.position, body.text)
        return interviews.show(user["id"], str(interview_id))

    # ---- For the machine that runs this ----

    @app.get("/healthz")
    def alive() -> dict:
        return {"ok": True}

    @app.get("/readyz")
    def ready(db: Db) -> dict:
        db.execute("SELECT 1")
        return {"ok": True}

    return app
