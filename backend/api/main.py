from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Haze SG API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/v1/psi/current")
async def current_psi():
    """Return latest PSI readings from NEA."""
    return {"message": "not yet implemented"}


@app.get("/api/v1/forecast")
async def forecast():
    """Return 24/48/72h PSI forecast."""
    return {"message": "not yet implemented"}
