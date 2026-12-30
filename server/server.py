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

import logging
import logging.config
import os
import socket
from uuid import uuid1

import aiofiles
from fastapi import FastAPI, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
from rq import Queue
from server.types import AnalysisRequestInput, AnalysisRequestOutput
from server.uploads import get_upload_dir, get_upload_file_path

print("MegaLinter Server starting…")
logging.config.fileConfig("logging.conf", disable_existing_loggers=False)  # type: ignore[attr-defined]
logger = logging.getLogger(__name__)

# Initialize FastAPI
server_id = "SRV_" + str(uuid1())
app = FastAPI(title="MegaLinter Server", version=os.environ.get("BUILD_VERSION", "DEV"))
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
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
                status_code=500, detail="Unable to load uploaded files for analysis"
            )
    # Defense in depth: a DNS name resolving to a private address at request time
    # must not reach the worker, even if it was public when the model validated it
    from megalinter.remote_fetch import RemoteFetchBlocked, check_public_url

    for url in (item.repositoryUrl, item.webHookUrl):
        if url:
            try:
                check_public_url(url)
            except (RemoteFetchBlocked, socket.gaierror):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="repositoryUrl and webHookUrl must be public http(s) URLs",
                )
    # Enqueue request in python RQ, so the worker handles it
    request_id = "RQ_" + str(uuid1())
    job = q.enqueue(
        "server.server_worker.processAnalysisRequest",
        item.model_dump(),
        request_id,
        server_id,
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
    file_upload_id = "FILE_" + str(uuid1())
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
        content = await file.read()  # async read
        await out_file.write(content)  # async write
    return {"filename": file.filename, "fileUploadId": file_upload_id}
