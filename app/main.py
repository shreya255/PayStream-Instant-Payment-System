from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.db import SessionLocal, engine
from app.models import Base
from app.seed import seed


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
    yield


app = FastAPI(title="PayStream", lifespan=lifespan)
app.include_router(router)
# Mounted last so API routes and /docs match first: / is the wallet, /checkout.html the shop demo.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
