import hmac
import os
import secrets
from contextlib import asynccontextmanager

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.security import APIKeyHeader
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from urlcheck import is_public_url, origin_of

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: str | None = Depends(api_key_header)):
    expected = os.environ["API_KEY"]
    if not hmac.compare_digest((key or "").encode(), expected.encode()):
        raise HTTPException(401, "Invalid or missing API key")


@asynccontextmanager
async def lifespan(app):
    if not os.environ.get("API_KEY"):
        raise RuntimeError("API_KEY must be set")
    yield


app = FastAPI(dependencies=[Depends(require_api_key)], lifespan=lifespan)


class NewDelivery(BaseModel):
    endpoint_url: str
    payload: dict


class NewDestination(BaseModel):
    endpoint_url: str
    rotate: bool = False


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)


@app.post("/deliveries", status_code=201)
def create(
    body: NewDelivery,
    response: Response,
    idempotency_key: str = Header(min_length=1, max_length=200, pattern=r"^[\x21-\x7e]+$"),
):
    if not is_public_url(body.endpoint_url):
        raise HTTPException(422, "endpoint_url must be a public http(s) URL")
    values = (body.endpoint_url, Jsonb(body.payload))
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO deliveries (idempotency_key, endpoint_url, payload) "
            "VALUES (%s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING "
            "RETURNING id",
            (idempotency_key, *values),
        ).fetchone()
        if row:
            return {"id": row[0]}
        job_id, same = conn.execute(
            "SELECT id, endpoint_url = %s AND payload = %s FROM deliveries "
            "WHERE idempotency_key = %s",
            (*values, idempotency_key),
        ).fetchone()
    if not same:
        raise HTTPException(409, "Idempotency-Key was used for a different request")
    response.status_code = 200
    return {"id": job_id}


@app.post("/destinations", status_code=201)
def create_secret(body: NewDestination):
    """The secret is returned only here. Give it to the receiver."""
    if not is_public_url(body.endpoint_url):
        raise HTTPException(422, "endpoint_url must be a public http(s) URL")
    on_conflict = "UPDATE SET secret = EXCLUDED.secret" if body.rotate else "NOTHING"
    origin, secret = origin_of(body.endpoint_url), secrets.token_urlsafe(32)
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO destinations (origin, secret) VALUES (%s, %s) "
            f"ON CONFLICT (origin) DO {on_conflict} RETURNING origin",
            (origin, secret),
        ).fetchone()
    if row is None:
        raise HTTPException(409, "This destination already has a secret")
    return {"origin": origin, "secret": secret}


@app.get("/deliveries/{job_id}")
def show(job_id: int):
    with connect() as conn:
        row = conn.execute(
            "SELECT status, attempts FROM deliveries WHERE id = %s", (job_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Not found")
    return {"id": job_id, "status": row[0], "attempts": row[1]}
