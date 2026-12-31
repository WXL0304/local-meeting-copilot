"""Requests to Ollama on this computer, and nowhere else: no proxy, no redirects, no models that run in the cloud."""
import http.client
import json
import math
import re
import threading
import urllib.error
import urllib.request

OLLAMA = "http://127.0.0.1:11434/api"
KEEP = "4h"  # Ollama unloads the model after this time without a question, so not within a meeting
LOCAL = set()  # models that check_local() has found on this computer


class ModelError(Exception):
    """The local model could not be used. The message says why, for the person at the keyboard."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None  # a redirect becomes an error, so no request goes on to another address


def within(seconds, call):
    """The result of the call, or a ModelError when it is not there in time. The limit covers everything, also a reply that trickles in."""
    done = []

    def work():
        try:
            done.append((call(), None))
        except BaseException as e:  # raised again below, where someone can see it
            done.append((None, e))
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(seconds)
    if not done:
        raise ModelError(f"Ollama did not finish within {seconds} seconds.")
    result, error = done[0]
    if error:
        raise error
    return result


def post(path, body, timeout=120):
    return within(timeout, lambda: request(path, body, timeout))


def request(path, body, timeout):
    """One request to Ollama on this computer: no proxy, no redirects. Every failure becomes a ModelError."""
    req = urllib.request.Request(f"{OLLAMA}/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(req, timeout=timeout) as r:
                reply = json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                text = e.read().decode(errors="replace")
                if e.code == 404 and "not found" in text:
                    raise ModelError(f"Ollama does not have {body.get('model')} yet. Run: ollama pull {body.get('model')}") from e
                raise ModelError(f"Ollama refused the request ({e.code}): {text[:300]}") from e
    except (OSError, http.client.HTTPException) as e:
        why = getattr(e, "reason", e)
        if isinstance(why, TimeoutError):
            raise ModelError(f"Ollama did not finish within {timeout} seconds.") from e
        if isinstance(why, ConnectionRefusedError):
            raise ModelError("Ollama is not running on this computer.") from e
        raise ModelError(f"The connection to Ollama broke ({why or type(e).__name__}).") from e
    except (ValueError, RecursionError) as e:
        raise ModelError("Ollama sent a reply that is not JSON.") from e
    if not isinstance(reply, dict):
        raise ModelError("Ollama sent a reply without the expected fields.")
    return reply


def check_local(model):
    """Ollama can also pass a request on to a model in the cloud. Such a model is refused before it gets a card or a question."""
    if (OLLAMA, model) in LOCAL:
        return
    if re.search(r"[:-]cloud\s*$", model, re.I):  # by its name, before Ollama asks its own server about it
        raise ModelError(f"{model} runs in the cloud, not on this computer, so it is not used.")
    about = post("show", {"model": model}, timeout=10)
    if about.get("remote_host") or about.get("remote_model"):
        raise ModelError(f"{model} runs in the cloud, not on this computer, so it is not used.")
    if not isinstance(about.get("details"), dict) or not about["details"]:
        raise ModelError(f"Ollama did not say where {model} runs, so it is not used.")
    LOCAL.add((OLLAMA, model))


def ollama(model, prompt, timeout=120, **options):
    check_local(model)
    body = {"model": model, "stream": False, "keep_alive": KEEP, "options": {"temperature": 0, **options}, "prompt": prompt}
    text = post("generate", body, timeout).get("response")
    if not isinstance(text, str):
        raise ModelError("Ollama sent a reply without a text.")
    return text


def embed(model, texts, size=None, timeout=120):
    """One vector of length 1 for each text, from a local Ollama embedding model. Unusable vectors are an error, not a result."""
    check_local(model)
    vectors = post("embed", {"model": model, "input": texts, "keep_alive": KEEP}, timeout).get("embeddings")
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
    return out
