import logging
import os
from hmac import compare_digest
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from validation_engine import ValidationError, decode_upload, evaluate
from validation_lab import run_lab
from scv_v20.submission_import import inspect_submission, validate_submission
from scv_v20.validation_engine import ValidationError as V20ValidationError, evaluate as evaluate_v20
from scv_v20.validation_lab import run_lab as run_lab_v20
from scv_v22.submission_import import inspect_submission as inspect_submission_v22, validate_submission as validate_submission_v22
from scv_v22.validation_engine import ValidationError as V22ValidationError, evaluate as evaluate_v22
from scv_v22.validation_engine import PostcodeReferenceUnavailable as V22PostcodeReferenceUnavailable
from scv_v22.validation_lab import run_lab as run_lab_v22
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints

from scv_v24.submission_import import inspect_submission as inspect_submission_v24, validate_submission as validate_submission_v24
from scv_v24.validation_engine import ValidationError as V24ValidationError, evaluate as evaluate_v24
from scv_v24.validation_engine import PostcodeReferenceUnavailable as V24PostcodeReferenceUnavailable
from scv_v24.validation_lab import run_lab as run_lab_v24

from scv_v25.submission_import import inspect_submission as inspect_submission_v25, validate_submission as validate_submission_v25
from scv_v25.validation_engine import ValidationError as V25ValidationError, evaluate as evaluate_v25
from scv_v25.validation_engine import PostcodeReferenceUnavailable as V25PostcodeReferenceUnavailable
from scv_v25.validation_lab import run_lab as run_lab_v25

from scv_v26.submission_import import inspect_submission as inspect_submission_v26, validate_submission as validate_submission_v26
from scv_v26.validation_engine import ValidationError as V26ValidationError, evaluate as evaluate_v26
from scv_v26.validation_engine import PostcodeReferenceUnavailable as V26PostcodeReferenceUnavailable
from scv_v26.validation_lab import run_lab as run_lab_v26

from scv_v27.submission_import import inspect_submission as inspect_submission_v27, validate_submission as validate_submission_v27
from scv_v27.validation_engine import ValidationError as V27ValidationError, evaluate as evaluate_v27
from scv_v27.validation_engine import PostcodeReferenceUnavailable as V27PostcodeReferenceUnavailable
from scv_v27.validation_lab import run_lab as run_lab_v27

from scv_v28.submission_import import inspect_submission as inspect_submission_v28, validate_submission as validate_submission_v28
from scv_v28.validation_engine import ValidationError as V28ValidationError, evaluate as evaluate_v28
from scv_v28.validation_engine import PostcodeReferenceUnavailable as V28PostcodeReferenceUnavailable
from scv_v28.validation_lab import run_lab as run_lab_v28

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
bearer = HTTPBearer(auto_error=False)
logger = logging.getLogger("uvicorn.error")
PostcodeKey = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{5,7}$")]
ReleaseID = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class PostcodeBatch(BaseModel):
    postcode_keys: list[PostcodeKey] = Field(min_length=1, max_length=5000)
    postcode_release: ReleaseID | None = None


def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    token = os.environ.get("SCV_LOOKUP_TOKEN")
    if not token:
        raise HTTPException(503, "Lookup service unavailable")
    if not credentials or not compare_digest(credentials.credentials.encode(), token.encode()):
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})


@app.get("/health")
def health():
    return {"status": "ok", "engine": "python", "version": "python-migration-1"}


@app.post("/postcodes/lookup", dependencies=[Depends(authenticate)])
def lookup(batch: PostcodeBatch):
    keys = list(dict.fromkeys(batch.postcode_keys))
    stage = "database_connection"
    try:
        with psycopg.connect(sslmode="verify-full", connect_timeout=10) as database:
            database.execute("SET LOCAL statement_timeout = '10s'")
            stage = "reference_release"
            release = batch.postcode_release
            if release is None:
                active = database.execute(
                    "SELECT release_id FROM scv_reference.current_postcode_release"
                ).fetchone()
                if active is None:
                    logger.warning("Postcode lookup unavailable stage=%s reason=missing_active_release", stage)
                    raise HTTPException(503, "No active postcode release")
                release = active[0]
            exists = database.execute(
                "SELECT EXISTS (SELECT 1 FROM scv_reference.postcode WHERE release_id = %s)",
                (release,),
            ).fetchone()[0]
            if not exists:
                logger.warning("Postcode lookup unavailable stage=%s reason=missing_release_data", stage)
                raise HTTPException(503, "Postcode release unavailable")
            stage = "postcode_query"
            found = database.execute(
                """
                SELECT postcode_key FROM scv_reference.postcode
                WHERE release_id = %s AND postcode_key = ANY(%s::text[])
                  AND termination_month IS NULL
                """,
                (release, keys),
            )
            matched = {row[0] for row in found}
    except psycopg.Error as error:
        logger.warning("Postcode lookup unavailable stage=%s error_type=%s", stage, type(error).__name__)
        raise HTTPException(503, "Postcode database unavailable") from None

    return {
        "postcode_release": release,
        "results": {key: "Found" if key in matched else "Not Found" for key in keys},
    }


@app.exception_handler(V28ValidationError)
@app.exception_handler(V27ValidationError)
@app.exception_handler(V26ValidationError)
@app.exception_handler(V25ValidationError)
@app.exception_handler(V24ValidationError)
@app.exception_handler(V22ValidationError)
@app.exception_handler(V20ValidationError)
@app.exception_handler(ValidationError)
async def invalid_file(request: Request, error: ValidationError):
    return JSONResponse({"message": str(error), "code": error.code}, status_code=400)


class ValidationRun(BaseModel):
    source: str = Field(max_length=20_000_000)
    selected: list[str] | None = None


class LabRun(BaseModel):
    code: str
    records: list[dict[str, str]] = Field(max_length=1000)
    file: str = Field(default="", max_length=20_000_000)
    condition: dict[str, str] = Field(default_factory=dict)


def postcode_lookup(keys):
    # Pin all chunks to the same release even if the active release changes.
    unique = list(dict.fromkeys(keys))
    release = None
    missing = []
    for start in range(0, len(unique), 5000):
        result = lookup(PostcodeBatch(postcode_keys=unique[start:start + 5000], postcode_release=release))
        release = result["postcode_release"]
        missing.extend(key for key, status in result["results"].items() if status == "Not Found")
    return {"release": release, "missing": missing}


@app.post("/api/import/inspect", dependencies=[Depends(authenticate)])
async def inspect_upload(request: Request):
    body = await request.body()
    if len(body) > 20_000_000:
        raise HTTPException(413, "Online test files must be smaller than 20 MB")
    return decode_upload(body)


@app.post("/api/validate", dependencies=[Depends(authenticate)])
def validate(run: ValidationRun):
    return evaluate(run.source, run.selected, postcode_lookup)


@app.post("/api/lab/run", dependencies=[Depends(authenticate)])
def lab(run: LabRun):
    return run_lab(run.code, run.records, run.file, run.condition, postcode_lookup)


class TextComponent(BaseModel):
    name: str
    source: str = Field(max_length=20_000_000)
    assignment: Literal["A", "B", "C", "D", "ABD", "ABCD"] | None = None


class SubmissionRun(BaseModel):
    files: list[TextComponent] = Field(max_length=4)
    selected: list[str] | None = None


@app.post("/api/v20/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v20(run: SubmissionRun):
    return inspect_submission(run.files)


@app.post("/api/v20/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v20(run: SubmissionRun):
    return validate_submission(run.files, run.selected, postcode_lookup)


@app.post("/api/v20/validate", dependencies=[Depends(authenticate)])
def validate_v20(run: ValidationRun):
    return evaluate_v20(run.source, run.selected, postcode_lookup)


@app.post("/api/v20/lab/run", dependencies=[Depends(authenticate)])
def lab_v20(run: LabRun):
    return run_lab_v20(run.code, run.records, run.file, run.condition, postcode_lookup)


class V22ReviewContext(BaseModel):
    # Browser-supplied inputs for DQ_17. These do not confer access.
    firm: str = Field(default="", max_length=120)
    creditUnion: bool | None = None


class V22ValidationRun(ValidationRun):
    context: V22ReviewContext = Field(default_factory=V22ReviewContext)


class V22SubmissionRun(SubmissionRun):
    context: V22ReviewContext = Field(default_factory=V22ReviewContext)


class V22LabRun(LabRun):
    context: V22ReviewContext = Field(default_factory=V22ReviewContext)


@app.post("/api/v22/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v22(run: V22SubmissionRun):
    return inspect_submission_v22(run.files)


@app.post("/api/v22/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v22(run: V22SubmissionRun):
    return validate_submission_v22(run.files, run.selected, postcode_lookup_v22, context=run.context.model_dump())


@app.post("/api/v22/validate", dependencies=[Depends(authenticate)])
def validate_v22(run: V22ValidationRun):
    return evaluate_v22(run.source, run.selected, postcode_lookup_v22, context=run.context.model_dump())


@app.post("/api/v22/lab/run", dependencies=[Depends(authenticate)])
def lab_v22(run: V22LabRun):
    return run_lab_v22(run.code, run.records, run.file, run.condition, postcode_lookup_v22, context=run.context.model_dump())


def postcode_lookup_v22(keys):
    try:
        return postcode_lookup(keys)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        raise V22PostcodeReferenceUnavailable() from error


class V24ReviewContext(BaseModel):
    # Browser-supplied inputs for DQ_17. These do not confer access.
    firm: str = Field(default="", max_length=120)
    creditUnion: bool | None = None


class V24ValidationRun(ValidationRun):
    context: V24ReviewContext = Field(default_factory=V24ReviewContext)


class V24SubmissionRun(SubmissionRun):
    context: V24ReviewContext = Field(default_factory=V24ReviewContext)


class V24LabRun(LabRun):
    context: V24ReviewContext = Field(default_factory=V24ReviewContext)


@app.post("/api/v24/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v24(run: V24SubmissionRun):
    return inspect_submission_v24(run.files)


@app.post("/api/v24/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v24(run: V24SubmissionRun):
    return validate_submission_v24(run.files, run.selected, postcode_lookup_v24, context=run.context.model_dump())


@app.post("/api/v24/validate", dependencies=[Depends(authenticate)])
def validate_v24(run: V24ValidationRun):
    return evaluate_v24(run.source, run.selected, postcode_lookup_v24, context=run.context.model_dump())


@app.post("/api/v24/lab/run", dependencies=[Depends(authenticate)])
def lab_v24(run: V24LabRun):
    return run_lab_v24(run.code, run.records, run.file, run.condition, postcode_lookup_v24, context=run.context.model_dump())


def postcode_lookup_v24(keys):
    try:
        return postcode_lookup(keys)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        raise V24PostcodeReferenceUnavailable() from error


class V25ReviewContext(BaseModel):
    # Browser-supplied inputs for DQ_17. These do not confer access.
    firm: str = Field(default="", max_length=120)
    creditUnion: bool | None = None


class V25ValidationRun(ValidationRun):
    context: V25ReviewContext = Field(default_factory=V25ReviewContext)


class V25SubmissionRun(SubmissionRun):
    context: V25ReviewContext = Field(default_factory=V25ReviewContext)


class V25LabRun(LabRun):
    context: V25ReviewContext = Field(default_factory=V25ReviewContext)


@app.post("/api/v25/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v25(run: V25SubmissionRun):
    return inspect_submission_v25(run.files)


@app.post("/api/v25/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v25(run: V25SubmissionRun):
    return validate_submission_v25(run.files, run.selected, postcode_lookup_v25, context=run.context.model_dump())


@app.post("/api/v25/validate", dependencies=[Depends(authenticate)])
def validate_v25(run: V25ValidationRun):
    return evaluate_v25(run.source, run.selected, postcode_lookup_v25, context=run.context.model_dump())


@app.post("/api/v25/lab/run", dependencies=[Depends(authenticate)])
def lab_v25(run: V25LabRun):
    return run_lab_v25(run.code, run.records, run.file, run.condition, postcode_lookup_v25, context=run.context.model_dump())


def postcode_lookup_v25(keys):
    try:
        return postcode_lookup(keys)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        raise V25PostcodeReferenceUnavailable() from error


class V26ReviewContext(BaseModel):
    # Browser-supplied inputs for DQ_17. These do not confer access.
    firm: str = Field(default="", max_length=120)
    creditUnion: bool | None = None


class V26ValidationRun(ValidationRun):
    context: V26ReviewContext = Field(default_factory=V26ReviewContext)


class V26SubmissionRun(SubmissionRun):
    context: V26ReviewContext = Field(default_factory=V26ReviewContext)


class V26LabRun(LabRun):
    context: V26ReviewContext = Field(default_factory=V26ReviewContext)


@app.post("/api/v26/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v26(run: V26SubmissionRun):
    return inspect_submission_v26(run.files)


@app.post("/api/v26/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v26(run: V26SubmissionRun):
    return validate_submission_v26(run.files, run.selected, postcode_lookup_v26, context=run.context.model_dump())


@app.post("/api/v26/validate", dependencies=[Depends(authenticate)])
def validate_v26(run: V26ValidationRun):
    return evaluate_v26(run.source, run.selected, postcode_lookup_v26, context=run.context.model_dump())


@app.post("/api/v26/lab/run", dependencies=[Depends(authenticate)])
def lab_v26(run: V26LabRun):
    return run_lab_v26(run.code, run.records, run.file, run.condition, postcode_lookup_v26, context=run.context.model_dump())


def postcode_lookup_v26(keys):
    try:
        return postcode_lookup(keys)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        raise V26PostcodeReferenceUnavailable() from error


class V27ReviewContext(BaseModel):
    # Browser-supplied inputs for DQ_17. These do not confer access.
    firm: str = Field(default="", max_length=120)
    creditUnion: bool | None = None


class V27ValidationRun(ValidationRun):
    context: V27ReviewContext = Field(default_factory=V27ReviewContext)


class V27SubmissionRun(SubmissionRun):
    context: V27ReviewContext = Field(default_factory=V27ReviewContext)


class V27LabRun(LabRun):
    context: V27ReviewContext = Field(default_factory=V27ReviewContext)


@app.post("/api/v27/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v27(run: V27SubmissionRun):
    return inspect_submission_v27(run.files)


@app.post("/api/v27/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v27(run: V27SubmissionRun):
    return validate_submission_v27(run.files, run.selected, postcode_lookup_v27, context=run.context.model_dump())


@app.post("/api/v27/validate", dependencies=[Depends(authenticate)])
def validate_v27(run: V27ValidationRun):
    return evaluate_v27(run.source, run.selected, postcode_lookup_v27, context=run.context.model_dump())


@app.post("/api/v27/lab/run", dependencies=[Depends(authenticate)])
def lab_v27(run: V27LabRun):
    return run_lab_v27(run.code, run.records, run.file, run.condition, postcode_lookup_v27, context=run.context.model_dump())


def postcode_lookup_v27(keys):
    try:
        return postcode_lookup(keys)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        raise V27PostcodeReferenceUnavailable() from error


class V28ReviewContext(BaseModel):
    # Browser-supplied inputs for DQ_17. These do not confer access.
    firm: str = Field(default="", max_length=120)
    creditUnion: bool | None = None
    accountStatusSettings: dict | None = None


class V28ValidationRun(ValidationRun):
    context: V28ReviewContext = Field(default_factory=V28ReviewContext)


class V28SubmissionRun(SubmissionRun):
    context: V28ReviewContext = Field(default_factory=V28ReviewContext)


class V28LabRun(LabRun):
    context: V28ReviewContext = Field(default_factory=V28ReviewContext)


@app.post("/api/v28/submission/inspect", dependencies=[Depends(authenticate)])
def inspect_components_v28(run: V28SubmissionRun):
    return inspect_submission_v28(run.files)


@app.post("/api/v28/submission/validate", dependencies=[Depends(authenticate)])
def validate_components_v28(run: V28SubmissionRun):
    return validate_submission_v28(run.files, run.selected, postcode_lookup_v28, context=run.context.model_dump())


@app.post("/api/v28/validate", dependencies=[Depends(authenticate)])
def validate_v28(run: V28ValidationRun):
    return evaluate_v28(run.source, run.selected, postcode_lookup_v28, context=run.context.model_dump())


@app.post("/api/v28/lab/run", dependencies=[Depends(authenticate)])
def lab_v28(run: V28LabRun):
    return run_lab_v28(run.code, run.records, run.file, run.condition, postcode_lookup_v28, context=run.context.model_dump())


def postcode_lookup_v28(keys):
    try:
        return postcode_lookup(keys)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        raise V28PostcodeReferenceUnavailable() from error
