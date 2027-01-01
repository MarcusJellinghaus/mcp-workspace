# Step 1: Warn and retry on an unreadable config

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`. Implement step 1 only, tests first. Keep the change minimal.

## WHERE

- `src/mcp_workspace/config.py`, `src/mcp_workspace/traffic_log.py`
- `tests/conftest.py`, `tests/test_config.py`, `tests/github_operations/test_traffic_log.py`

## WHAT

```python
# config.py
_TOML_POSITION_RE = re.compile(r"\((at line \d+, column \d+|at end of document)\)\Z")
_last_warning: str | None = None
_warning_lock = threading.Lock()

class _ConfigUnreadableError(Exception): ...

def _read_config() -> dict[str, Any] | None: ...      # None = exists but unreadable
def _warn_unreadable(path: Path, exc: Exception) -> None: ...
def _load_config() -> dict[str, Any]: ...             # _read_config() or {}
@functools.cache
def _resolve_traffic_log_dir() -> Path | None: ...    # raises _ConfigUnreadableError, so it isn't cached
def get_traffic_log_dir() -> Path | None: ...         # no cache decorator
```

## HOW

- `get_traffic_log_dir` stays a plain module attribute, so tests can still replace it.
- In `log_request`: set `directory: Path | None = None`, then call `config.get_traffic_log_dir()` inside the `try`. The existing skip warning prints a placeholder such as `folder not resolved` when `directory` is `None`.
- `conftest._traffic_log_off`: clear `config._resolve_traffic_log_dir`'s cache and `monkeypatch.setattr(config, "_last_warning", None)`.
- `test_config.TestGetTrafficLogDir._clear_cache` uses the new cache.
- Add no handling for `expanduser()`: the `try` in `log_request` covers it.

## ALGORITHM

```
_read_config: try tomllib.loads(path.read_text("utf-8"))   # no exists() check
    FileNotFoundError -> data = {}
    any other Exception -> _warn_unreadable(path, exc); return None
    reset _last_warning; return data
_warn_unreadable: text = path + type name (+ position, TOMLDecodeError only, via regex)
    under lock: if text == _last_warning: return; _last_warning = text
    logger.warning(text)              # never str(exc), never exc_info
_resolve_traffic_log_dir: data = _read_config()        # not _load_config(), which hides None as {}
    data is None -> raise _ConfigUnreadableError
    else today's get_traffic_log_dir logic on data
get_traffic_log_dir: return _resolve_traffic_log_dir(); on _ConfigUnreadableError return None
```

## DATA

The warning holds the file path, the exception type name and, for a syntax error, `at line X, column Y` or `at end of document`.

## TESTS

- `tests/test_config.py`:
  - one warning for a syntax error, with path, type and position;
  - no file content in it, including a duplicate-key error (its message quotes key names);
  - wrong encoding (`b"\xff\xfe"`) and `config.toml` being a directory both warn;
  - a missing file is silent;
  - repeated calls warn once; a changed type or position warns again; a successful read resets;
  - several threads give one warning;
  - an unreadable config is retried; a missing file and `traffic_log = false` stay cached.
- `tests/github_operations/test_traffic_log.py`:
  - `log_request` does not raise when `get_traffic_log_dir` raises `RuntimeError` (patch it; `expanduser` behaviour differs per platform);
  - broken config → no line; fixed config → the same process logs. Use the real `get_traffic_log_dir`, imported at module level, and patch `get_user_app_data_dir` to `tmp_path`.
- Slow or integration tests: none.
