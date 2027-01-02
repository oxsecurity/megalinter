# mypy: ignore-errors
"""
https://medium.com/@mike.p.moritz/using-docker-compose-to-deploy-a-lightweight-python-rest-api-with-a-job-queue-37e6072a209b

DEV:
docker build -t megalinter-server:dev --platform linux/amd64 -f server/Dockerfile-dev .
DOCKER_DEFAULT_PLATFORM=linux/amd64 docker-compose -f server/docker-compose-dev.yml up

TEST:
docker pull --platform linux/amd64 ghcr.io/oxsecurity/megalinter-server:alpha
DOCKER_DEFAULT_PLATFORM=linux/amd64 docker-compose -f server/docker-compose.yml up

"""

import asyncio
import contextlib
import logging
import logging.config
import os
from uuid import uuid4

import aiofiles
from fastapi import FastAPI, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from megalinter.request_url import REFUSED_URL_MESSAGE, find_refused_field
from redis import Redis
from rq import Queue
from server.request_guard import RequestGuardMiddleware, list_allowed_origins
from server.types import AnalysisRequestInput, AnalysisRequestOutput
from server.uploads import (
    DEFAULT_LIFETIME_SECONDS,
    MEGABYTE,
    get_upload_dir,
    get_upload_file_path,
    get_upload_lifetime,
    get_upload_max_size,
    remove_expired_uploads,
)

REMOVE_EXPIRED_UPLOADS_INTERVAL_SECONDS = 600

print("MegaLinter Server starting…")
logging.config.fileConfig("logging.conf", disable_existing_loggers=False)  # type: ignore[attr-defined]
logger = logging.getLogger(__name__)


# Uploads that were never analyzed, or kept to be analyzed again
async def remove_expired_uploads_regularly():
    while True:
        await run_in_threadpool(remove_expired_uploads)
        await asyncio.sleep(REMOVE_EXPIRED_UPLOADS_INTERVAL_SECONDS)


@contextlib.asynccontextmanager
async def lifespan(_app):
    # An invalid value stops the API, instead of silently keeping the uploads forever
    get_upload_lifetime()
    task = asyncio.create_task(remove_expired_uploads_regularly())
    yield
    task.cancel()


# Initialize FastAPI
server_id = "SRV_" + str(uuid4())
app = FastAPI(
    title="MegaLinter Server",
    version=os.environ.get("BUILD_VERSION", "DEV"),
    lifespan=lifespan,
    max_body_size=get_upload_max_size(),
)
app.add_middleware(RequestGuardMiddleware)
# Without this variable, browsers do not let other web sites read the answers
allowed_origins = list_allowed_origins()
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
logging.info("Fast API: " + app.version)
# Initialize redis connection
redis_host: str = os.environ.get(
    "MEGALINTER_SERVER_REDIS_HOST", "megalinter_server_redis"
)
redis_port: int = int(os.environ.get("MEGALINTER_SERVER_REDIS_PORT", 6379))
redis_queue: str = os.environ.get(
    "MEGALINTER_SERVER_REDIS_QUEUE", "megalinter:queue:requests"
)
if redis_port != "":
    redis = Redis(host=redis_host, port=redis_port, db=0)
    logging.info("REDIS Connection: " + str(redis.info()))
    # Initialize redis Queue
    MEGALINTER_RQ_WORKER_DEFAULT_TIMEOUT: int = int(
        os.environ.get("MEGALINTER_RQ_WORKER_DEFAULT_TIMEOUT", 1200)
    )
    q = Queue(
        redis_queue,
        connection=redis,
        default_timeout=MEGALINTER_RQ_WORKER_DEFAULT_TIMEOUT,
    )
    logging.info("REDIS Queue: " + str(q.name))
else:
    redis = None


# Post a new request to MegaLinter
@app.post(
    "/analysis",
    response_model=AnalysisRequestOutput,
    status_code=status.HTTP_201_CREATED,
    summary="Requests a new analysis using repository url or snippet",
    description="""If the analysis initialization is successful, an id will be returned.
    If webHookUrl is provided, every time a linter will be completed, the result will be sent to this HTTP webhook
    """,
)
async def request_analysis(
    item: AnalysisRequestInput,
) -> AnalysisRequestOutput:
    # If file type, check it has been uploaded previously
    if item.fileUploadId:
        try:
            uploaded_file_path = get_upload_dir(item.fileUploadId)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid file upload id",
            )
        if not os.path.isdir(uploaded_file_path):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Uploaded files not found: they are removed once analyzed, or "
                "after their lifetime. Upload them again",
            )
    # Resolving a name can be slow: do not block the other requests
    refused_field = await run_in_threadpool(find_refused_field, item)
    if refused_field:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{refused_field} {REFUSED_URL_MESSAGE}",
        )
    # Enqueue request in python RQ, so the worker handles it
    request_id = "RQ_" + str(uuid4())
    job = q.enqueue(
        "server.server_worker.processAnalysisRequest",
        item.model_dump(),
        request_id,
        server_id,
        # RQ keeps the failed requests one year by default, with their snippet
        failure_ttl=DEFAULT_LIFETIME_SECONDS,
    )
    result = AnalysisRequestOutput(
        request_id=request_id, server_id=server_id, job_id=str(job.id)
    )
    return result


@app.post("/upload-file")
async def create_upload_file(file: UploadFile):
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a filename",
        )
    file_upload_id = "FILE_" + str(uuid4())
    uploaded_file_path = get_upload_dir(file_upload_id)
    try:
        uploaded_file = get_upload_file_path(uploaded_file_path, file.filename)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file has an invalid filename",
        )
    os.makedirs(uploaded_file_path)
    async with aiofiles.open(uploaded_file, "wb") as out_file:
        while content := await file.read(MEGABYTE):  # async read
            await out_file.write(content)  # async write
    return {"filename": file.filename, "fileUploadId": file_upload_id}
