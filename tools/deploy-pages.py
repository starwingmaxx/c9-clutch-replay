#!/usr/bin/env python3
"""Deploy the C9 Clutch Replay static site to Cloudflare Pages.

Static-only variant of the Direct Upload flow (cf. the voiceclerk deploy
script): no Worker, so the deployment POST carries only the manifest and the
branch — no ``_worker.bundle``.

  1. GET  /accounts/<id>/pages/projects/c9-clutch-replay   (create if 404)
  2. GET  /accounts/<id>/pages/projects/c9-clutch-replay/upload-token -> JWT
  3. POST /pages/assets/check-missing   {hashes}                  (JWT auth)
  4. POST /pages/assets/upload          [{key, value(b64), metadata, base64}]
  5. POST /pages/assets/upsert-hashes   {hashes}
  6. POST /accounts/<id>/pages/projects/c9-clutch-replay/deployments
     multipart form: manifest {"/path": hash}, branch
  7. Poll until the deploy stage settles.

Asset hashes are BLAKE3(base64(contents) + extension-without-dot), hex,
truncated to 32 chars — the exact algorithm in wrangler's createFileHasher.

Auth uses the custom.cloudflare-api connector token via the same surrogate
mechanism as bin/cloudflare_api.py (Pages: Edit scope). Token values are
never printed.

Usage:
  deploy-pages.py --branch <branch> [--dist <dir>]
  (branch == production branch "main" creates a production deployment;
   any other branch creates a preview deployment.)

Requires the `blake3` Python package (e.g. run under a venv that has it).
Deploys only: index.html, assets/, data/ (the static site).
"""
import argparse
import base64
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

import blake3

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.cloudflare.com/client/v4"
PROVIDER = "custom.cloudflare-api"
HOSTS = ["api.cloudflare.com"]
ACCOUNT = "71f3136f43dfd3c8019ee5f2da271fb1"
PROJECT = "c9-clutch-replay"
PRODUCTION_BRANCH = "main"
COMPAT_DATE = "2026-12-05"

# Only these paths are part of the deployed static site.
DEPLOY_PREFIXES = ("index.html", "assets/", "data/")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def api(method, path, *, jwt=None, json_body=None, raw_body=None, content_type=None):
    data = raw_body
    if json_body is not None:
        data = json.dumps(json_body).encode()
        content_type = "application/json"
    request = urllib.request.Request(BASE + path, method=method, data=data)
    if jwt is not None:
        request.add_header("Authorization", "Bearer " + jwt)
    else:
        add_surrogate_to_request(request, PROVIDER, allowed_hosts=HOSTS)
    if content_type:
        request.add_header("Content-Type", content_type)
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=120) as response:
            return response.status, read_json_response(response)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            body = {}
        return e.code, body


def fail(step, status, body):
    print(f"FAIL at {step}: HTTP {status}: {json.dumps(body)[:600]}")
    raise SystemExit(1)


def asset_hash(content: bytes, extension: str) -> str:
    h = blake3.blake3()
    h.update(base64.b64encode(content))
    h.update(extension.encode())
    return h.hexdigest()[:32]


def multipart(parts, boundary):
    out = b""
    for name, filename, ctype, body in parts:
        out += f"--{boundary}\r\n".encode()
        disp = f'Content-Disposition: form-data; name="{name}"'
        if filename:
            disp += f'; filename="{filename}"'
        out += (disp + "\r\n").encode()
        if ctype:
            out += f"Content-Type: {ctype}\r\n".encode()
        out += b"\r\n" + body + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branch", required=True)
    parser.add_argument(
        "--dist",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
    )
    args = parser.parse_args()
    dist = os.path.abspath(args.dist)

    # Collect static assets (only the deployed prefixes).
    assets = {}
    for root, _dirs, files in os.walk(dist):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, dist).replace(os.sep, "/")
            if not rel.startswith(DEPLOY_PREFIXES):
                continue
            if "/." in "/" + rel or rel.startswith("."):
                continue
            with open(full, "rb") as f:
                content = f.read()
            ext = os.path.splitext(name)[1].lstrip(".")
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if ext == "js":
                ctype = "application/javascript"
            assets["/" + rel] = {
                "hash": asset_hash(content, ext),
                "size": len(content),
                "content_type": ctype,
                "content": content,
            }
    print(f"assets: {len(assets)} files, "
          f"{sum(a['size'] for a in assets.values())} bytes")

    # 0. Ensure the Pages project exists.
    status, body = api("GET", f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}")
    if status == 404:
        status, body = api(
            "POST", f"/accounts/{ACCOUNT}/pages/projects",
            json_body={"name": PROJECT, "production_branch": PRODUCTION_BRANCH},
        )
        if status != 200 or not body.get("success"):
            fail("project-create", status, body)
        print("project created")
    elif status != 200 or not body.get("success"):
        fail("project-get", status, body)
    else:
        print("project exists")

    # 1. Upload token (JWT).
    status, body = api(
        "GET", f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}/upload-token"
    )
    if status != 200 or not body.get("success"):
        fail("upload-token", status, body)
    jwt = body["result"]["jwt"]
    print("upload-token: ok")

    hashes = [a["hash"] for a in assets.values()]

    # 2. Check which hashes the server is missing.
    status, body = api(
        "POST", "/pages/assets/check-missing", jwt=jwt, json_body={"hashes": hashes}
    )
    if status != 200 or not body.get("success"):
        fail("check-missing", status, body)
    missing = body.get("result") or []
    print(f"check-missing: {len(missing)} of {len(hashes)} missing")

    # 3. Upload missing assets.
    if missing:
        payload = [
            {
                "key": a["hash"],
                "value": base64.b64encode(a["content"]).decode(),
                "metadata": {"contentType": a["content_type"]},
                "base64": True,
            }
            for a in assets.values()
            if a["hash"] in missing
        ]
        status, body = api("POST", "/pages/assets/upload", jwt=jwt, json_body=payload)
        if status != 200 or not body.get("success"):
            fail("assets/upload", status, body)
        print(f"assets/upload: uploaded {len(payload)} file(s)")

    # 4. Upsert hashes (best effort, like wrangler).
    status, body = api(
        "POST", "/pages/assets/upsert-hashes", jwt=jwt, json_body={"hashes": hashes}
    )
    print(f"upsert-hashes: HTTP {status} success={body.get('success')}")

    # 5. Create the deployment (static: manifest + branch only).
    manifest = {path: a["hash"] for path, a in assets.items()}
    outer_boundary = "----deployment" + uuid.uuid4().hex
    outer = multipart(
        [
            ("manifest", None, None, json.dumps(manifest).encode()),
            ("branch", None, None, args.branch.encode()),
        ],
        outer_boundary,
    )
    status, body = api(
        "POST",
        f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}/deployments",
        raw_body=outer,
        content_type=f"multipart/form-data; boundary={outer_boundary}",
    )
    if status != 200 or not body.get("success"):
        fail("deployments", status, body)
    deployment = body["result"]
    dep_id = deployment["id"]
    print(f"deployment created: id={dep_id} url={deployment.get('url')} "
          f"env={deployment.get('environment')}")

    # 6. Poll until the deploy stage settles.
    for _ in range(40):
        time.sleep(3)
        status, body = api(
            "GET", f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}/deployments/{dep_id}"
        )
        if status != 200:
            continue
        stage = body["result"].get("latest_stage") or {}
        print(f"  stage: {stage.get('name')} / {stage.get('status')}")
        if stage.get("name") == "deploy":
            if stage.get("status") == "success":
                print(f"DEPLOY SUCCESS: {deployment.get('url')}")
                return 0
            if stage.get("status") in ("failure", "canceled"):
                print(f"DEPLOY FAILED: {json.dumps(body['result'])[:800]}")
                return 1
    print("DEPLOY TIMEOUT: stage did not settle in 120s")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
