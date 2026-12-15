from fastapi import FastAPI

from reviewdesk import __version__
from reviewdesk.api.reviews import router as reviews_router

app = FastAPI(title="ReviewDesk", version=__version__)
app.include_router(reviews_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
