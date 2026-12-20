# NeverPaid

Use [OpenRouter](https://openrouter.ai)'s free models — and **never fall back to a paid one**.

Free tiers churn constantly: models appear, disappear, or quietly stop being free, and a config that silently falls back to a paid model can burn your balance overnight. NeverPaid scans the public catalogue, diffs each scan against the last, verifies a model actually answers and calls tools before you trust it, and generates configs that contain only free models.

- **Zero dependencies** — Python 3.9+ standard library only
- **No API key needed** for scanning (public models endpoint); `probe` uses your own key
- **Never-paid guarantee** — `probe` refuses non-`:free` model ids, generated configs contain only free models
- A model only counts as free if *every* price component (prompt, completion, request, cache) is zero

## Usage

```bash
python3 never_paid.py scan                    # fetch free models, save snapshot, show what changed
python3 never_paid.py list --tools            # list free models (only tool-capable ones)
python3 never_paid.py diff                    # changes between the two most recent snapshots
python3 never_paid.py probe <model-id>        # verify a model answers + calls tools (needs OPENROUTER_API_KEY)
python3 never_paid.py config --format pi      # free-only config for Pi (also: openclaw, json)
python3 never_paid.py recommend               # rank free models for agent use, best first
```

Or install it: `pip install .` then run `never-paid scan` etc.

Example output:

```
15 free models (scanned 2026-12-20T00:48:00+00:00)
  nvidia/nemotron-3-ultra-550b-a55b:free                 ctx=1,000,000  tools
  ...

Changes:
  + prime-intellect/intellect-4:free
```

## Daily check (cron)

```cron
48 8 * * * python3 /path/to/never_paid.py scan >> ~/never-paid.log 2>&1
```

Snapshots are stored in `~/.cache/never-paid/`.

## License

MIT
