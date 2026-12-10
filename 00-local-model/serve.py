#!/usr/bin/env python3
"""Thin OpenAI-compatible wrapper in front of LM Studio.

Why: builds talk to http://localhost:8000/v1 and never hardcode a model
name or port. Swapping models = edit config.yaml, restart this file.

Usage:
    python3 serve.py            # reads config.yaml next to it
    python3 serve.py --model helios-4b   # one-off override
"""
import argparse
import sys
from pathlib import Path

import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import httpx

CONFIG_PATH = Path(__file__).parent / "config.yaml"


def load_config(model_override: str | None) -> dict:
    cfg = yaml.safe_load(CONFIG_PATH.read_text())
    if model_override:
        cfg["model"] = model_override
    return cfg


app = FastAPI(title="gtm local-model wrapper")
client = httpx.AsyncClient(timeout=600)


@app.get("/health")
async def health():
    return {"status": "ok", "config": str(CONFIG_PATH)}


@app.get("/v1/models")
async def models():
    cfg = load_config(None)
    upstream = await client.get(f"{cfg['base_url']}/models")
    data = upstream.json().get("data", [])
    # Only advertise the configured model so builds can't drift off-config.
    return {"object": "list", "data": [m for m in data if m["id"] == cfg["model"]] or data}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    cfg = load_config(None)
    body = await request.json()
    body["model"] = cfg["model"]  # config wins over whatever the caller asked for
    body.setdefault("temperature", cfg.get("defaults", {}).get("temperature", 0.2))
    upstream = await client.post(f"{cfg['base_url']}/chat/completions", json=body)
    return JSONResponse(upstream.json(), status_code=upstream.status_code)


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="override config.yaml model for this run")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    cfg = load_config(args.model)
    print(f"serving model '{cfg['model']}' via {cfg['base_url']} on port {args.port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port)
