"""Tiny check that a Mistral API key works. Prints results, never the key.

Run: MISTRAL_API_KEY=... python check_mistral.py
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://api.mistral.ai/v1"
MODEL = os.environ.get("MISTRAL_CHECK_MODEL", "ministral-8b-2512")


def say(level, title, text):
    print(f"{title}: {text}")
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::{level} title={title}::{text}")


def call(method, path, key, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:300]
    except urllib.error.URLError as e:
        return 0, f"could not reach api.mistral.ai ({e.reason})"


def main():
    key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not key:
        say("error", "No key", "MISTRAL_API_KEY is empty or not set (check the secret name).")
        return 1
    say("notice", "Key found", f"{len(key)} characters long")

    status, body = call("GET", "/models", key)
    if status != 200:
        say("error", "Key rejected", f"GET /models answered HTTP {status}: {body}")
        return 1
    names = sorted(m["id"] for m in body.get("data", []))
    say("notice", "Key accepted", f"{len(names)} models visible, e.g. {', '.join(names[:5])}")

    status, body = call("POST", "/chat/completions", key, {
        "model": MODEL,
        "messages": [{"role": "user", "content": "Reply with exactly: Mistral works"}],
        "max_tokens": 10,
    })
    if status != 200:
        say("error", "Chat failed", f"{MODEL} answered HTTP {status}: {body}")
        return 1
    reply = body["choices"][0]["message"]["content"].strip()
    say("notice", "Chat worked", f"{MODEL} replied: {reply!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
