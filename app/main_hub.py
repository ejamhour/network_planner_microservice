import asyncio
import os
import socket
import secrets
from typing import Dict
from fastapi import FastAPI, HTTPException, Header, Depends, Request
from pydantic import BaseModel
import time
import secrets
from contextlib import asynccontextmanager
import httpx
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from app.version import __version__
from app.routes_sdk import router as sdk_router
from app.routes_examples import router as examples_router
from app.routes_projects import router as projects_router
from app.routes_project_results import router as project_results_router
from app.legacy.routes_project_schemas import discovery_router

# Configuration
MAX_IDLE_SECONDS = int(os.getenv("PLANNING_MAX_IDLE_SECONDS", "3600"))
WORKER_REQUEST_TIMEOUT = float(os.getenv("PLANNING_WORKER_REQUEST_TIMEOUT", "600"))

STARTUP_LOCK = asyncio.Lock()

# Registry structure: 
# user_id -> {"token": str, "port": Optional[int], "process": Optional[Process], "last_active": float}
user_registry: Dict[str, dict] = {}

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start the background reaper
    reaper_task = asyncio.create_task(idle_worker_reaper())
    yield
    # Cleanup on shutdown
    reaper_task.cancel()
    for user_id in list(user_registry.keys()):
        await stop_worker(user_id)

class RegisterResponse(BaseModel):
    user_id: str
    token: str

def find_free_port(start_port: int = 15000, max_attempts: int = 200) -> int:
    for port in range(start_port, start_port + max_attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(('127.0.0.1', port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free ports available")

async def start_worker_instance(user_id: str) -> int:
    port = find_free_port()
    
    # Inherit container logs: undrained subprocess pipes can block long-running workers.
    process = await asyncio.create_subprocess_exec(
        "uvicorn", "app.main:app", # Ensure this path is correct
        "--host", "127.0.0.1",
        "--port", str(port),
        "--log-level", "error"
    )
    
    max_retries = 30
    async with httpx.AsyncClient() as client:
        for i in range(max_retries):
            # Check if the process crashed immediately
            if process.returncode is not None:
                print(f"ERROR: Worker process died for user {user_id}; exit code {process.returncode}")
                raise RuntimeError("Worker process failed to start.")

            try:
                # Use a minimal timeout for the health check
                await client.get(f"http://127.0.0.1:{port}/", timeout=0.1)
                
                # Success: update registry
                user_registry[user_id]["port"] = port
                user_registry[user_id]["process"] = process
                user_registry[user_id]["last_active"] = time.time()
                return port
            except (httpx.ConnectError, httpx.TimeoutException):
                await asyncio.sleep(0.2)
    
    process.terminate()
    raise RuntimeError(f"Worker timed out after {max_retries} attempts on port {port}")

async def verify_token(user_id: str, x_token: str = Header(...)):
    """Dependency to validate user existence and token authenticity"""
    
    if user_id not in user_registry:
        raise HTTPException(status_code=404, detail="User not registered")
    if user_registry[user_id]["token"] != x_token:
        raise HTTPException(status_code=401, detail="Invalid token")
    return user_id
       
async def stop_worker(user_id: str):
    """Gracefully terminates a worker and clears its registry data"""
    data = user_registry.get(user_id)
    if not data or not data.get("process"):
        return

    proc = data["process"]
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except (asyncio.TimeoutError, ProcessLookupError):
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    
    data["port"] = None
    data["process"] = None

async def idle_worker_reaper():
    """Background task to kill workers with no recent activity"""
    while True:
        await asyncio.sleep(30)
        now = time.time()
        for user_id, data in list(user_registry.items()):
            if data["port"] and (now - data["last_active"] > MAX_IDLE_SECONDS):
                print(f"Reaping idle worker for user: {user_id}")
                await stop_worker(user_id)

async def proxy_request(worker_port: int, path: str, request: Request):
    """
    Transparently forwards any HTTP request to the local worker.
    """
    url = f"http://127.0.0.1:{worker_port}/{path}"
    
    # Copy original headers excluding 'host' to avoid routing issues
    headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}

    client = httpx.AsyncClient()
    
    # Build the outgoing request as a clone of the incoming one
    rp_req = client.build_request(
        method=request.method,
        url=url,
        headers=headers,
        params=request.query_params,
        content=request.stream() # Streams body to prevent memory spikes
    )

    # Execute the request and stream the response back to the user
    rp_resp = await client.send(rp_req, stream=True)

    return StreamingResponse(
        rp_resp.aiter_raw(),
        status_code=rp_resp.status_code,
        headers=dict(rp_resp.headers),
        background=BackgroundTask(rp_resp.aclose) # Ensures client closure
    )

async def _close_proxy(response, client):
    try:
        await response.aclose()
    finally:
        await client.aclose()


#----------------------------------------------

hub_app = FastAPI(title="Network Planning Hub", version=__version__, lifespan=lifespan)
from app.calibration.api import router as calibration_router
from app.calibration.reconfiguration import router as reconfiguration_router
from app.calibration.reconfigured_project import router as reconfigured_project_router
hub_app.include_router(reconfiguration_router)
hub_app.include_router(reconfigured_project_router)
hub_app.include_router(calibration_router)
hub_app.include_router(sdk_router)
hub_app.include_router(examples_router)
hub_app.include_router(discovery_router)
hub_app.include_router(projects_router)
hub_app.include_router(project_results_router)
hub_app.mount("/dist", StaticFiles(directory="dist"), name="dist")

@hub_app.get("/status")
async def service_status():
    """Read-only readiness probe; does not register sessions or start workers."""
    return {"status": "running", "service": "networking", "version": __version__}


@hub_app.post("/register")
async def register_user(user_id: str | None = None):
    """Create a new session. The optional user ID is a label."""
    session_id = secrets.token_hex(16)
    token = secrets.token_urlsafe(32)
    user_registry[session_id] = {
        "label": user_id,
        "token": token,
        "port": None,
        "process": None,
        "last_active": time.time(),
    }
    return {"user_id": session_id, "token": token, "status": "ready_for_provisioning"}


@hub_app.post("/{user_id}/session/reset")
async def reset_session(user_id: str, x_token: str = Header(...)):
    """Reset the worker for an authenticated session."""
    async with STARTUP_LOCK:
        await verify_token(user_id, x_token)
        await stop_worker(user_id)
        user_registry[user_id]["last_active"] = time.time()
    return {"status": "ready_for_provisioning"}


@hub_app.api_route("/{user_id}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def route_request(user_id: str, path: str, request: Request):
    token = request.headers.get("X-Token")
    
    if not token:
        raise HTTPException(status_code=401, detail="X-Token header missing")
    
    if user_id not in user_registry:
        raise HTTPException(status_code=404, detail="User not registered")
        
    if user_registry[user_id]["token"] != token:
        raise HTTPException(status_code=403, detail="Invalid token")

    user_data = user_registry[user_id]
    user_data["last_active"] = time.time()

    # Just-In-Time Provisioning
    if user_data["port"] is None or (user_data["process"] and user_data["process"].returncode is not None):
        async with STARTUP_LOCK:
            
            # 3. Double-check: Did another request already start it while we waited?
            if user_data["port"] is None or (user_data["process"] and user_data["process"].returncode is not None):
                print(f"DEBUG: Starting worker for {user_id} under lock protection.")
                await start_worker_instance(user_id)

    worker_port = user_data["port"]
    url = f"http://127.0.0.1:{worker_port}/{path}"
    
    # Transparent Proxy Logic
    proxy_headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}
    client = httpx.AsyncClient(timeout=WORKER_REQUEST_TIMEOUT)
    
    try:
        rp_req = client.build_request(
            method=request.method,
            url=url,
            headers=proxy_headers,
            params=request.query_params,
            content=request.stream()
        )
        
        rp_resp = await client.send(rp_req, stream=True)
        
        return StreamingResponse(
            rp_resp.aiter_raw(),
            status_code=rp_resp.status_code,
            headers=dict(rp_resp.headers),
            background=BackgroundTask(_close_proxy, rp_resp, client)
        )

    except httpx.TimeoutException as exc:
        await client.aclose()
        raise HTTPException(
            status_code=504,
            detail=(f"Planning worker request timed out ({type(exc).__name__}; "
                    f"configured timeout {WORKER_REQUEST_TIMEOUT:g} seconds). "
                    "Increase PLANNING_WORKER_REQUEST_TIMEOUT on the network service "
                    "and keep the SDK client timeout higher."),
        ) from exc
    except httpx.RequestError as exc:
        await client.aclose()
        raise HTTPException(
            status_code=502,
            detail=f"Planning worker connection failed ({type(exc).__name__}): {exc}",
        ) from exc
    except Exception:
        await client.aclose()
        raise
