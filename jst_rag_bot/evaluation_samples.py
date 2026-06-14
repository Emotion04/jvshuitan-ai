import json
import os
from datetime import datetime


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EVAL_DIR = os.path.join(BASE_DIR, "eval")
RUNTIME_SAMPLES_PATH = os.path.join(EVAL_DIR, "runtime_samples.jsonl")
MINIMAL_SAMPLES_PATH = os.path.join(EVAL_DIR, "minimal_samples.json")


def _ensure_eval_dir():
    os.makedirs(EVAL_DIR, exist_ok=True)


def _append_jsonl(path, payload):
    _ensure_eval_dir()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _is_success_response(response):
    result = response.get("result") if isinstance(response, dict) else {}
    if isinstance(result, dict) and result:
        code = result.get("code")
        return code in (0, 200)
    tool_calls = response.get("tool_calls_made") if isinstance(response, dict) else []
    if isinstance(tool_calls, list) and tool_calls:
        last_result = (tool_calls[-1] or {}).get("result") or {}
        return last_result.get("code") in (0, 200)
    return False


def build_runtime_sample(user_input, response):
    response = response if isinstance(response, dict) else {}
    semantic = response.get("semantic") or {}
    selected_api = response.get("selected_api") or {}
    return {
        "recorded_at": datetime.now().isoformat(timespec="seconds"),
        "user_input": user_input or response.get("user_input", ""),
        "route_type": response.get("route_type", ""),
        "route_reason": response.get("route_reason", ""),
        "semantic": semantic,
        "selected_api": {
            "name": selected_api.get("name", ""),
            "api_path": selected_api.get("api_path", ""),
            "description": selected_api.get("description", ""),
        } if isinstance(selected_api, dict) else {},
        "biz": response.get("biz", {}) if isinstance(response.get("biz"), dict) else {},
        "result": response.get("result", {}) if isinstance(response.get("result"), dict) else {},
        "requires_user_input": bool(response.get("requires_user_input")),
        "missing_required_params": response.get("missing_required_params", []),
        "tool_calls_made": response.get("tool_calls_made", []),
        "success": _is_success_response(response),
    }


def record_runtime_sample(user_input, response):
    try:
        _append_jsonl(RUNTIME_SAMPLES_PATH, build_runtime_sample(user_input, response))
    except Exception:
        return False
    return True


def load_minimal_samples():
    if not os.path.exists(MINIMAL_SAMPLES_PATH):
        return []
    try:
        with open(MINIMAL_SAMPLES_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []
