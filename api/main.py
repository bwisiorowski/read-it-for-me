import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from rag import db
from rag.llm import LLMError

app = FastAPI(title="read-it-for-me")


# {"detail": message}, as in FastAPI's own errors
@app.exception_handler(psycopg.OperationalError)
def database_down(request: Request, error: psycopg.OperationalError) -> JSONResponse:
    return JSONResponse({"detail": db.not_reachable(error)}, status_code=503)


@app.exception_handler(LLMError)
def ollama_failed(request: Request, error: LLMError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.exception_handler(ValueError)
def bad_request(request: Request, error: ValueError) -> JSONResponse:  # a missing book, a wrong mode
    return JSONResponse({"detail": str(error)}, status_code=400)
