from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.middleware.auth import ClerkMiddleware
from api.routers import count, usage, settings, keys, billing

app = FastAPI(title="ClaudeTokenUsageData API", version="0.1.0")

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(ClerkMiddleware)

app.include_router(count.router,    prefix="/v1/count",    tags=["count"])
app.include_router(usage.router,    prefix="/v1/usage",    tags=["usage"])
app.include_router(settings.router, prefix="/v1/settings", tags=["settings"])
app.include_router(keys.router,     prefix="/v1/keys",     tags=["keys"])
app.include_router(billing.router,  prefix="/v1/billing",  tags=["billing"])
