"""FindBack HTTP API. Firebase ID tokens are checked on every private endpoint."""
import logging
import os
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
import json
import store

logger = logging.getLogger(__name__)
app = FastAPI(title="FindBack", docs_url=None, redoc_url=None, openapi_url=None)
ROOT = Path(__file__).resolve().parent

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

@app.get("/")
def home():
    return FileResponse(ROOT / "index.html", media_type="text/html")

@app.get("/health")
def health():
    return {"service":"FindBack","status":"running","storage":"Firestore","authentication":"Firebase"}

def user(request):
    header=request.headers.get("authorization","")
    if not header.startswith("Bearer ") or len(header)>10000:
        raise HTTPException(401,"Sign in to continue.")
    try:
        uid=store.identity(header[7:])
    except Exception:
        raise HTTPException(401,"Invalid or expired login.") from None
    return uid

def is_admin(uid):
    return bool(os.environ.get("ADMIN_UID")) and uid==os.environ["ADMIN_UID"]

def admin(uid):
    if not is_admin(uid):
        raise HTTPException(403,"Custodian access required.")

async def body(request, limit):
    if request.headers.get("content-type","").split(";")[0]!="application/json":
        raise HTTPException(415,"Expected JSON.")
    content=bytearray()
    async for chunk in request.stream():
        if len(content)+len(chunk)>limit:
            raise HTTPException(413,"Request too large.")
        content.extend(chunk)
    try:
        data=json.loads(content)
        if not isinstance(data,dict):
            raise ValueError
        return data
    except (ValueError,UnicodeError):
        raise HTTPException(400,"Invalid JSON.") from None

def perform(operation):
    try:
        return operation()
    except PermissionError as exc:
        raise HTTPException(403,str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from None
    except Exception:
        # Never return service-account information or internal stack traces.
        logger.error("FindBack backend operation failed.")
        raise HTTPException(503,"Cloud service unavailable. Please try again.") from None

@app.get("/me")
def me(request:Request):
    uid=user(request)
    return {"uid":uid,"admin":is_admin(uid)}

@app.get("/reports")
def reports(request:Request):
    uid=user(request)
    return perform(lambda:store.cloud().reports(uid))

@app.post("/reports",status_code=201)
async def save_report(request:Request):
    uid=await run_in_threadpool(user,request)
    data=await body(request,500000)
    return await run_in_threadpool(perform,lambda:store.cloud().create(uid,data))

@app.get("/matches")
def matches(request:Request):
    uid=user(request)
    return perform(lambda:store.cloud().matches(uid))

@app.get("/claims")
def claims(request:Request):
    uid=user(request)
    return perform(lambda:store.cloud().claims(uid))

@app.post("/claim",status_code=201)
async def claim(request:Request):
    uid=await run_in_threadpool(user,request)
    data=await body(request,4000)
    return await run_in_threadpool(perform,lambda:store.cloud().claim(uid,data))

@app.post("/visual-review")
async def review(request:Request):
    uid=await run_in_threadpool(user,request)
    data=await body(request,4000)
    return await run_in_threadpool(perform,lambda:store.cloud().retry_review(uid,data.get("id")))

@app.get("/desk")
def desk(request:Request):
    uid=user(request)
    admin(uid)
    return perform(lambda:store.cloud().desk())

@app.post("/decision")
async def decide(request:Request):
    uid=await run_in_threadpool(user,request)
    admin(uid)
    data=await body(request,4000)
    return await run_in_threadpool(perform,lambda:store.cloud().decide(data))

@app.get("/photo/{rid}")
def photo(rid:str,request:Request):
    uid=user(request)
    raw=perform(lambda:store.cloud().photo(uid,rid,is_admin(uid)))
    return Response(raw,media_type="image/jpeg")

if __name__=="__main__":
    import uvicorn
    uvicorn.run(app,host=os.environ.get("HOST","127.0.0.1"),port=int(os.environ.get("PORT","8080")))
