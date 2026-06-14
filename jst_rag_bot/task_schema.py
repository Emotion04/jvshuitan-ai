"""Task plan schema used by the planner/executor pipeline."""

TASK_PLAN_VERSION = "1.3"

TASK_PLAN_SCHEMA = {
    "version": TASK_PLAN_VERSION,
    "user_input": "",
    "analysis": "",
    "semantic": {
        "intent": "",
        "subject": "",
        "operation": "",
        "action_family": "",
        "api_path": "",
        "pagination": None,
        "filters": [],
        "sort": [],
        "time_range": None,
        "identifier": None,
        "confidence": 0.0,
        "needs_clarification": False,
        "ambiguity_reason": "",
    },
    "selected_api": {
        "name": "",
        "api_path": "",
        "description": "",
    },
    "requires_api_selection": False,
    "api_candidates": [], # List of API meta objects
    "requires_user_input": False,
    "missing_required_params": [
        {
            "name": "",
            "type": "string",
            "description": "",
        }
    ],
    "tasks": [
        {
            "tool_name": "",
            "api_path": "",
            "args": {},
            "args_variants": [],
            "pagination": {},
            "reason": "",
        }
    ],
    "state": "pending", # pending, planning, executing, completed, failed
}


def create_empty_plan(user_input=""):
    return {
        "version": TASK_PLAN_VERSION,
        "user_input": user_input or "",
        "analysis": "",
        "semantic": {},
        "selected_api": {},
        "requires_api_selection": False,
        "api_candidates": [],
        "requires_user_input": False,
        "missing_required_params": [],
        "tasks": [],
        "state": "pending",
    }
