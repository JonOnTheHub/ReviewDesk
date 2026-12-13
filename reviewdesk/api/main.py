from fastapi import FastAPI

from reviewdesk import __version__

app = FastAPI(title="ReviewDesk", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
