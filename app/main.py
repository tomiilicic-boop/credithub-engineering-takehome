"""FastAPI app entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import models  # noqa: F401 — register models on Base
from .db import Base, engine
from .audit import router as audit_router
from .loans import router as loans_router
from .payments import router as payments_router
from .seed import router as seed_router

Base.metadata.create_all(bind=engine)

app = FastAPI(title="CreditHub take-home — loan servicing slice")

# Allow the Vite dev server (port 5137) to call the API directly if the
# proxy isn't used.  In production this would be locked down.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5137"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(loans_router)
app.include_router(payments_router)
app.include_router(audit_router)
app.include_router(seed_router)


@app.get("/health")
def health():
    return {"status": "ok"}
