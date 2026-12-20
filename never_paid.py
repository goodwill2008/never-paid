#!/usr/bin/env python3
"""NeverPaid — use OpenRouter's free models, and never fall back to a paid one.

Free tiers churn: models appear, disappear, or quietly stop being free.
NeverPaid scans the public catalogue, diffs each scan against the last,
verifies a model actually answers (and calls tools) before you trust it,
and emits ready-to-use configs that contain *only* free models.

Zero dependencies (Python 3.9+ stdlib). Scanning needs no API key;
`probe` uses your own OPENROUTER_API_KEY from the environment.

Usage:
    python3 never_paid.py scan                 # scan + show what changed
    python3 never_paid.py list [--tools]       # list free models
    python3 never_paid.py diff                 # changes since previous scan
    python3 never_paid.py probe <model-id>     # verify a model answers + calls tools
    python3 never_paid.py config --format pi   # emit a free-only config (pi|openclaw|json)
    python3 never_paid.py recommend            # rank free models for agent use
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://openrouter.ai/api/v1"
CACHE = Path.home() / ".cache" / "never-paid"
SNAPSHOT, PREVIOUS = CACHE / "snapshot.json", CACHE / "previous.json"
PRICE_FIELDS = ("prompt", "completion", "request", "input_cache_read", "input_cache_write")


def _request(url, key=None, payload=None, timeout=30, retries=2):
    headers = {"User-Agent": "never-paid/0.2", "Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers, data=data)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError:
            raise  # a real answer from the server; retrying won't change it
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
    raise last


def _zero(value):
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        return False


def is_free(model):
    """Free means *every* price component present is zero — no surprises.

    Any pricing field we do not recognise (image, audio, web search, ...)
    must also be zero; an unparsable price counts as not free.
    """
    pricing = model.get("pricing") or {}
    if not all(_zero(pricing.get(f)) for f in ("prompt", "completion")):
        return False
    return all(_zero(v) for v in pricing.values())


def summarize(model):
    return {
        "id": model.get("id"),
        "name": model.get("name"),
        "context_length": model.get("context_length"),
        "supports_tools": "tools" in (model.get("supported_parameters") or []),
    }


def scan():
    models = sorted((summarize(m) for m in _request(API + "/models").get("data", [])
                     if is_free(m)), key=lambda m: m["id"] or "")
    snapshot = {"scanned_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "count": len(models), "models": models}
    CACHE.mkdir(parents=True, exist_ok=True)
    if SNAPSHOT.exists():
        PREVIOUS.write_text(SNAPSHOT.read_text())
    tmp = SNAPSHOT.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False))
    tmp.replace(SNAPSHOT)  # atomic: a crashed scan never corrupts the snapshot
    return snapshot


def load(path):
    return json.loads(path.read_text()) if path.exists() else None


def diff(old, new):
    old_ids = {m["id"] for m in (old or {}).get("models", [])}
    new_ids = {m["id"] for m in new["models"]}
    return sorted(new_ids - old_ids), sorted(old_ids - new_ids)


def probe(model_id, key):
    """One tiny chat + one tool call. Returns (ok, detail). Never retries paid."""
    if not model_id.endswith(":free") and model_id != "openrouter/free":
        return False, "refusing to probe a non-free model id (never-paid guarantee)"
    tool = {"type": "function", "function": {
        "name": "ping", "description": "Reply with pong.",
        "parameters": {"type": "object", "properties": {}}}}
    try:
        resp = _request(API + "/chat/completions", key=key, timeout=60, payload={
            "model": model_id, "max_tokens": 64,
            "messages": [{"role": "user", "content": "Call the ping tool."}],
            "tools": [tool]})
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
    cost = (resp.get("usage") or {}).get("cost")
    if cost not in (None, 0, 0.0):
        return False, f"probe was billed (cost={cost}) — not actually free"
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    if msg.get("tool_calls"):
        return True, "answers and calls tools"
    if msg.get("content"):
        return True, "answers (no tool call returned)"
    return False, f"empty response: {str(resp)[:200]}"


def config(snapshot, fmt):
    # Best-first (same ranking as `recommend`), so the first entry a tool
    # picks up is the most agent-capable free model, not alphabetically first.
    ranked = recommend(snapshot)
    models = [m for m in ranked if m["supports_tools"]] or ranked
    if fmt == "json":
        return json.dumps({"free_models": [m["id"] for m in models]}, indent=2)
    if fmt == "pi":
        return json.dumps({"providers": {"openrouter": {"models": [
            {"id": m["id"], "name": m["name"], "contextWindow": m["context_length"],
             "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}
            for m in models]}}}, indent=2)
    if fmt == "openclaw":
        lines = ["# Free-only models — generated by never-paid. No paid fallback."]
        lines += [f"openclaw config set agents.defaults.model.fallbacks "
                  f"'[\"openrouter/{m['id']}\"]'" for m in models[:1]]
        lines += [f"# also free: openrouter/{m['id']}" for m in models[1:]]
        return "\n".join(lines)
    raise ValueError(fmt)


def recommend(snapshot):
    """Rank for agent use: tool support first, then context, penalize routers."""
    def score(m):
        s = (m["context_length"] or 0) / 1e6
        if m["supports_tools"]:
            s += 10
        if m["id"] in ("openrouter/free",) or m["id"].startswith("~"):
            s -= 5  # routers/aliases can silently switch models under you
        if "toolcall" in m["id"]:
            s -= 3  # routing helpers, not general chat models
        return s
    return sorted(snapshot["models"], key=score, reverse=True)


def print_list(snapshot, tools_only=False):
    models = [m for m in snapshot["models"] if m["supports_tools"] or not tools_only]
    print(f"{len(models)} free models (scanned {snapshot['scanned_at']})")
    for m in models:
        ctx = f"{m['context_length']:,}" if m["context_length"] else "?"
        print(f"  {m['id']:<55} ctx={ctx:<10} {'tools' if m['supports_tools'] else ''}")


def print_diff(old, new):
    added, removed = diff(old, new)
    if not added and not removed:
        print("No changes since last scan.")
    for mid in added:
        print(f"  + {mid}")
    for mid in removed:
        print(f"  - {mid}  (removed or no longer free)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan"); p_scan.add_argument("--json", action="store_true")
    p_list = sub.add_parser("list"); p_list.add_argument("--tools", action="store_true")
    p_list.add_argument("--json", action="store_true")
    sub.add_parser("diff")
    p_probe = sub.add_parser("probe"); p_probe.add_argument("model")
    p_cfg = sub.add_parser("config")
    p_cfg.add_argument("--format", choices=["pi", "openclaw", "json"], default="json")
    p_rec = sub.add_parser("recommend"); p_rec.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            old, new = load(SNAPSHOT), scan()
            if args.json:
                added, removed = diff(old, new)
                print(json.dumps({**new, "added": added, "removed": removed},
                                 indent=2, ensure_ascii=False))
            else:
                print_list(new)
                if old:
                    print("\nChanges:"); print_diff(old, new)
        elif args.command == "list":
            snap = load(SNAPSHOT) or scan()
            if args.json:
                print(json.dumps(snap, indent=2, ensure_ascii=False))
            else:
                print_list(snap, args.tools)
        elif args.command == "diff":
            new = load(SNAPSHOT)
            if not new:
                print("No snapshot yet — run `scan` first.", file=sys.stderr); return 1
            print_diff(load(PREVIOUS), new)
        elif args.command == "probe":
            key = os.environ.get("OPENROUTER_API_KEY")
            if not key:
                print("Set OPENROUTER_API_KEY first (your own key; probe only calls free models).",
                      file=sys.stderr); return 1
            ok, detail = probe(args.model, key)
            print(("OK  " if ok else "FAIL") + f" {args.model}: {detail}")
            return 0 if ok else 1
        elif args.command == "recommend":
            snap = load(SNAPSHOT) or scan()
            if args.json:
                print(json.dumps(recommend(snap), indent=2, ensure_ascii=False)); return 0
            print("Recommended free models for agent use (best first):")
            for i, m in enumerate(recommend(snap)[:10], 1):
                ctx = f"{m['context_length']:,}" if m["context_length"] else "?"
                print(f"  {i:>2}. {m['id']:<55} ctx={ctx}")
            print("\nRouters/aliases (openrouter/free, ~...) rank low: they can "
                  "switch models under you without notice.")
        elif args.command == "config":
            print(config(load(SNAPSHOT) or scan(), args.format))
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"Network error: {exc}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
