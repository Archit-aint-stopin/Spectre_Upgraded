
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as assistant_router
from app.api.file_routes import router as file_router
from app.memory.database import initialize_database
from app.services.folder_access import initialize_folder_access, resume_monitoring


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    initialize_folder_access()
    resume_monitoring()
    yield


app = FastAPI(
    title="Spectre API",
    version="0.5.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(assistant_router)
app.include_router(file_router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "spectre-api",
    }
