import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from never_paid import is_free, diff, probe, config, recommend

def model(**pricing):
    return {"pricing": pricing}

def test_free_requires_all_zero():
    assert is_free(model(prompt="0", completion="0"))
    assert is_free(model(prompt="0", completion="0", request="0"))
    assert not is_free(model(prompt="0", completion="0.001"))
    assert not is_free(model(prompt="0", completion="0", request="0.01"))
    assert not is_free(model(prompt="0", completion="0", input_cache_read="0.1"))
    assert not is_free(model(prompt="0", completion="0", image="0.01"))
    assert not is_free(model(prompt="0", completion="0", web_search="free?"))
    assert not is_free({})

def test_diff():
    old = {"models": [{"id": "a:free"}, {"id": "b:free"}]}
    new = {"models": [{"id": "b:free"}, {"id": "c:free"}]}
    assert diff(old, new) == (["c:free"], ["a:free"])

def test_probe_refuses_paid():
    ok, detail = probe("openai/gpt-5", key="x")
    assert not ok and "non-free" in detail

def test_config_free_only():
    snap = {"models": [{"id": "a:free", "name": "A", "context_length": 1000,
                        "supports_tools": True}]}
    assert "a:free" in config(snap, "pi")
    assert "a:free" in config(snap, "openclaw")

def test_config_is_best_first_not_alphabetical():
    snap = {"models": [
        {"id": "aaa/small:free", "name": "S", "context_length": 8000,
         "supports_tools": True},
        {"id": "zzz/big:free", "name": "B", "context_length": 1000000,
         "supports_tools": True}]}
    out = config(snap, "openclaw")
    assert "zzz/big:free" in out.splitlines()[1]
    assert recommend(snap)[0]["id"] == "zzz/big:free"
