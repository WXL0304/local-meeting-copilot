"""Requests to Ollama on this computer, and nowhere else: no proxy, no redirects, no models that run in the cloud.

Before every request that holds text, Ollama is asked where the model runs and which version of it is installed. That
check cannot see what Ollama itself does. To rule out the cloud completely, start Ollama with OLLAMA_NO_CLOUD=1.
"""
import http.client
import json
import math
import re
import socket
import threading
import time

HOST, PORT = "127.0.0.1", 11434
LARGEST = 8 * 1024 * 1024  # bytes in one reply; 64 vectors need about 1.5 million. It also limits the time to read the JSON
KEEP = "1h"  # Ollama unloads the model after this time without a question


class ModelError(Exception):
    """The local model could not be used. The message says why, for the person at the keyboard."""


class UnusableModel(ModelError):
    """The same, but waiting does not help: someone has to change something first."""


def until(seconds):
    """The end of a time limit. Every request below takes such an end, so one limit can cover several requests."""
    return time.monotonic() + seconds, seconds


def request(path, body, end):
    """One request to Ollama. At the end of the time limit the connection is closed, which also makes Ollama stop.

    http.client knows no proxies and follows no redirects. The JSON is read after that and cannot be stopped, but LARGEST
    keeps it to a fraction of a second, and a reply that is late by then is not used.
    """
    late, (end, limit) = threading.Event(), end
    too_slow = ModelError(f"Ollama did not finish within {limit:g} seconds.")
    left = end - time.monotonic()
    if left <= 0:
        raise too_slow
    link = http.client.HTTPConnection(HOST, PORT, timeout=left)

    def cut():
        late.set()
        try:
            plug.shutdown(socket.SHUT_RDWR)  # wakes up a read that waits, also when the reply only trickles in
        except OSError:
            pass  # closed already
    clock = None
    try:
        link.connect()
        plug = link.sock  # the link itself forgets it when the reply begins
        clock = threading.Timer(max(0, end - time.monotonic()), cut)  # what is left after connecting
        clock.daemon = True
        clock.start()
        link.request("POST" if body else "GET", f"/api/{path}", json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
        reply = link.getresponse()
        text = reply.read(LARGEST + 1)
        if len(text) <= LARGEST and reply.length:  # a read with a size does not complain about a reply that was cut short
            raise http.client.IncompleteRead(text, reply.length)
    except ConnectionRefusedError as e:
        raise ModelError("Ollama is not running on this computer.") from e
    except (OSError, http.client.HTTPException) as e:
        if late.is_set() or isinstance(e, TimeoutError):
            raise too_slow from e
        raise ModelError(f"The connection to Ollama broke ({e or type(e).__name__}).") from e
    finally:
        if clock:
            clock.cancel()
        link.close()
    if late.is_set():
        raise too_slow
    if len(text) > LARGEST:
        raise ModelError("Ollama sent a reply that is far too long.")
    if reply.status != 200:
        said = text.decode(errors="replace")
        if reply.status == 404 and "not found" in said and body:
            raise missing(body.get("model"))
        raise ModelError(f"Ollama refused the request ({reply.status}): {said[:300]}")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as e:
        raise ModelError("Ollama sent a reply that is not JSON.") from e
    if not isinstance(data, dict):
        raise ModelError("Ollama sent a reply without the expected fields.")
    if time.monotonic() > end:  # reading it took too long
        raise too_slow
    return data


def missing(model):
    return UnusableModel(f"Ollama does not have {model} yet. Run: ollama pull {model}")


def installed(model, end):
    """The digest of a model that runs on this computer. Asked again before each question, because the same name can
    come to stand for another model, or for one in the cloud."""
    cloud = UnusableModel(f"{model} runs in the cloud, not on this computer, so it is not used.")
    if re.search(r"[:-]cloud\s*$", model, re.I):  # by its name, before Ollama asks its own server about it
        raise cloud
    about = request("show", {"model": model}, end)
    if about.get("remote_host") or about.get("remote_model"):
        raise cloud
    if not isinstance(about.get("details"), dict) or not about["details"]:
        raise UnusableModel(f"Ollama did not say where {model} runs, so it is not used.")
    full = (model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest").lower()
    models = request("tags", None, end).get("models")
    entry = next((m for m in models if isinstance(m, dict) and str(m.get("name")).lower() == full), None) if isinstance(models, list) else None
    if entry is None:
        raise missing(model)
    if entry.get("remote_host") or entry.get("remote_model"):
        raise cloud
    if not isinstance(entry.get("digest"), str) or not entry["digest"]:
        raise UnusableModel(f"Ollama did not say which version of {model} is installed, so it is not used.")
    return entry["digest"]


def ollama(model, prompt, seconds=120, **options):
    end = until(seconds)
    installed(model, end)
    body = {"model": model, "stream": False, "keep_alive": KEEP, "options": {"temperature": 0, **options}, "prompt": prompt}
    text = request("generate", body, end).get("response")
    if not isinstance(text, str):
        raise ModelError("Ollama sent a reply without a text.")
    return text


def embed(model, texts, end, digest=None, size=None):
    """(One vector of length 1 for each text, the digest of the model). Unusable vectors are an error, not a result."""
    now = installed(model, end)
    if digest and now != digest:
        raise UnusableModel(f"{model} is not the same model as before.")
    vectors = request("embed", {"model": model, "input": texts, "keep_alive": KEEP}, end).get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ModelError(f"{model} did not return one vector for each text.")
    out = []
    for v in vectors:
        if not isinstance(v, list) or not v or len(v) != (size := size or len(v)):
            raise ModelError(f"{model} returned vectors of different or zero size.")
        try:
            length = math.hypot(*v) if all(type(x) in (int, float) for x in v) else 0
        except OverflowError:  # a whole number too large for a float
            length = 0
        if not 1e-100 < length < math.inf:  # false for nan too; smaller numbers lose their digits
            raise ModelError(f"{model} returned a vector that is not usable numbers.")
        out.append([x / length for x in v])
    return out, now
