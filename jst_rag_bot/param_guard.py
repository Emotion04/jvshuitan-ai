import re
from datetime import datetime


def _coerce_positive_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    text = str(value or "").strip()
    if not text.isdigit():
        return None
    parsed = int(text)
    return parsed if parsed > 0 else None


def _is_empty(value):
    return value in (None, "", [], {})


def _safe_int(value):
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        text = str(value or "").strip()
        if re.fullmatch(r"[+-]?\d+", text):
            return int(text)
    except Exception:
        return None
    return None


def _safe_float(value):
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value or "").strip()
        if not text:
            return None
        return float(text)
    except Exception:
        return None


def _normalize_list_value(value):
    if isinstance(value, list):
        return [item for item in value if item not in (None, "")]
    if isinstance(value, str):
        return [part.strip() for part in re.split(r"[，,、\s]+", value) if part.strip()]
    if value in (None, ""):
        return []
    return [value]


def _extract_enum_values(description):
    text = str(description or "").strip()
    if not text:
        return []
    candidates = []
    patterns = [
        r"(?:可选值(?:为)?|枚举(?:值)?(?:为)?|取值(?:为)?|状态)\s*[（(]?\s*[:：]?\s*([^）)\n]+)",
        r"[（(]([^）)]*(?:/[A-Za-z0-9_\u4e00-\u9fff-]+)+[^）)]*)[）)]",
    ]
    for pattern in patterns:
        for match in re.findall(pattern, text, re.I):
            for item in re.split(r"[、,，;/；\s]+", str(match or "").strip()):
                token = str(item or "").strip().strip(":.：")
                if not token or len(token) > 40:
                    continue
                if any(word in token for word in ("必填", "可选", "默认", "示例", "最大", "长度", "范围", "格式")):
                    continue
                candidates.append(token)
    return list(dict.fromkeys(candidates))


def _extract_time_format(description, example=None):
    text = f"{description or ''} {example or ''}"
    formats = {
        "yyyy-MM-dd HH:mm:ss": r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$",
        "yyyy-MM-dd": r"^\d{4}-\d{2}-\d{2}$",
    }
    for label, pattern in formats.items():
        if label.lower() in text.lower():
            return label, pattern
    if re.search(r"\d{4}-\d{1,2}-\d{1,2}\s+\d{2}:\d{2}:\d{2}", str(example or "")):
        return "yyyy-MM-dd HH:mm:ss", formats["yyyy-MM-dd HH:mm:ss"]
    if re.search(r"\d{4}-\d{1,2}-\d{1,2}$", str(example or "").strip()):
        return "yyyy-MM-dd", formats["yyyy-MM-dd"]
    return "", ""


def _extract_length_and_range(description, param_type):
    text = str(description or "").strip()
    result = {
        "max_length": None,
        "max_items": None,
        "min_value": None,
        "max_value": None,
        "date_range": None,
    }
    if not text:
        return result
    max_length_match = re.search(r"最大长度\s*(\d{1,6})", text)
    if max_length_match:
        result["max_length"] = int(max_length_match.group(1))
    max_items_match = re.search(r"(?:最多|最大(?:支持)?)\s*(\d{1,6})\s*(?:条|个)", text)
    if max_items_match:
        result["max_items"] = int(max_items_match.group(1))
    if param_type in ("integer", "number"):
        max_value_match = re.search(r"(?:最大值?(?:是)?|最大|上限)\s*(\d{1,10})(?!\s*(?:条|个|天|位|字符|长度))", text)
        if max_value_match:
            result["max_value"] = float(max_value_match.group(1))
        min_value_match = re.search(r"(?:最小值?(?:是)?|最小|下限)\s*(\d{1,10})", text)
        if min_value_match:
            result["min_value"] = float(min_value_match.group(1))
    date_range_match = re.search(r"(\d{4}-\d{2}-\d{2})\s*[~～\-]\s*(\d{4}-\d{2}-\d{2})", text)
    if date_range_match:
        result["date_range"] = (date_range_match.group(1), date_range_match.group(2))
    return result


def _build_issue(name, param, message, issue_type="invalid"):
    return {
        "name": name,
        "type": param.get("type", "string"),
        "description": message,
        "issue_type": issue_type,
    }


def _resolve_param_references(ref_text, params, current_name=""):
    text = str(ref_text or "").strip()
    if not text:
        return []
    if text in params and text != current_name:
        return [text]
    scored = []
    for name, param in params.items():
        if name == current_name:
            continue
        description = str(param.get("description") or "")
        score = 0
        if text and text == description:
            score += 4
        if text and description.startswith(text):
            score += 3
        if text and text in description:
            score += 2
        if text and text in name:
            score += 1
        if score:
            scored.append((score, name))
    if scored:
        scored.sort(key=lambda item: (-item[0], item[1]))
        return list(dict.fromkeys(name for _, name in scored))
    if any(keyword in text for keyword in ("时间", "时间段", "时间条件")):
        resolved = []
        for name, param in params.items():
            if name == current_name:
                continue
            description = str(param.get("description") or "")
            if any(token in name for token in ("begin", "end", "start", "finish")) or "时间" in description:
                resolved.append(name)
        return list(dict.fromkeys(resolved))
    return []


def _validate_single_param(name, value, param):
    issues = []
    param_type = str(param.get("type") or "string")
    description = str(param.get("description") or "")
    example = param.get("example")
    enum_values = _extract_enum_values(description)
    fmt_label, fmt_pattern = _extract_time_format(description, example=example)
    constraints = _extract_length_and_range(description, param_type)

    if _is_empty(value):
        return issues

    if enum_values:
        values = _normalize_list_value(value)
        invalid_values = [item for item in values if str(item) not in enum_values]
        if invalid_values:
            issues.append(_build_issue(name, param, f"取值不合法，可选值应为：{' / '.join(enum_values[:12])}"))

    if fmt_pattern:
        values = _normalize_list_value(value) if isinstance(value, list) else [value]
        for item in values:
            text = str(item or "").strip()
            if not text:
                continue
            if not re.fullmatch(fmt_pattern, text):
                issues.append(_build_issue(name, param, f"时间格式不合法，应为 {fmt_label}"))
                break
        if constraints.get("date_range"):
            start_text, end_text = constraints["date_range"]
            start_dt = datetime.strptime(start_text, "%Y-%m-%d")
            end_dt = datetime.strptime(end_text, "%Y-%m-%d")
            for item in values:
                text = str(item or "").strip()
                if not text or not re.fullmatch(fmt_pattern, text):
                    continue
                parsed = datetime.strptime(text[:19] if len(text) >= 19 else text, "%Y-%m-%d %H:%M:%S" if "HH:mm:ss" in fmt_label else "%Y-%m-%d")
                if parsed < start_dt or parsed > end_dt.replace(hour=23, minute=59, second=59):
                    issues.append(_build_issue(name, param, f"时间超出允许范围，应在 {start_text} ~ {end_text} 之间"))
                    break

    max_length = constraints.get("max_length")
    if isinstance(max_length, int) and max_length > 0:
        values = _normalize_list_value(value) if isinstance(value, list) else [value]
        too_long = any(len(str(item or "")) > max_length for item in values)
        if too_long:
            issues.append(_build_issue(name, param, f"长度超限，最大长度为 {max_length}"))

    max_items = constraints.get("max_items")
    if isinstance(max_items, int) and max_items > 0:
        values = _normalize_list_value(value)
        if values and len(values) > max_items:
            issues.append(_build_issue(name, param, f"数量超限，最多允许 {max_items} 个"))

    min_value = constraints.get("min_value")
    max_value = constraints.get("max_value")
    if min_value is not None or max_value is not None:
        values = _normalize_list_value(value) if isinstance(value, list) else [value]
        for item in values:
            number = _safe_float(item)
            if number is None:
                continue
            if min_value is not None and number < min_value:
                issues.append(_build_issue(name, param, f"取值过小，最小允许 {min_value:g}"))
                break
            if max_value is not None and number > max_value:
                issues.append(_build_issue(name, param, f"取值过大，最大允许 {max_value:g}"))
                break
    return issues


def _validate_cross_param_rules(api_meta, args):
    params = {
        param["name"]: param
        for param in (api_meta or {}).get("params", [])
        if isinstance(param, dict) and param.get("name")
    }
    issues = []
    seen = set()
    for name, param in params.items():
        description = str(param.get("description") or "")
        if not description:
            continue

        pair_match = re.search(r"与([A-Za-z0-9_\u4e00-\u9fff]+)二选一必填", description)
        if pair_match:
            others = _resolve_param_references(pair_match.group(1), params, current_name=name)
            other = others[0] if others else pair_match.group(1)
            rule_key = tuple(sorted([name, other])) + ("xor_required",)
            if rule_key not in seen:
                seen.add(rule_key)
                if _is_empty(args.get(name)) and _is_empty(args.get(other)):
                    message = f"`{name}` 与 `{other}` 二选一必填"
                    issues.append(_build_issue(name, param, message, issue_type="cross_param"))
                    if other in params:
                        issues.append(_build_issue(other, params[other], message, issue_type="cross_param"))

        combo_match = re.search(r"与([A-Za-z0-9_\u4e00-\u9fff]+)\+([A-Za-z0-9_\u4e00-\u9fff]+)组合不能同时为空", description)
        if combo_match:
            first = combo_match.group(1)
            second = combo_match.group(2)
            rule_key = (name, first, second, "combo_required")
            if rule_key not in seen:
                seen.add(rule_key)
                current_ok = not _is_empty(args.get(name))
                combo_ok = not _is_empty(args.get(first)) and not _is_empty(args.get(second))
                if not current_ok and not combo_ok:
                    message = f"`{name}` 或 `{first}+{second}` 组合至少提供一组"
                    issues.append(_build_issue(name, param, message, issue_type="cross_param"))

        empty_match = re.search(r"与([A-Za-z0-9_\u4e00-\u9fff]+)不能同时为空", description)
        if empty_match:
            refs = _resolve_param_references(empty_match.group(1), params, current_name=name)
            if len(refs) >= 2:
                other = "+".join(refs[:2])
                other_values = [args.get(item) for item in refs[:2]]
                other_empty = any(_is_empty(item) for item in other_values)
            else:
                other = refs[0] if refs else empty_match.group(1)
                other_empty = _is_empty(args.get(other))
            rule_key = tuple(sorted([name, other])) + ("not_both_empty",)
            if rule_key not in seen:
                seen.add(rule_key)
                if _is_empty(args.get(name)) and other_empty:
                    message = f"`{name}` 与 `{other}` 不能同时为空"
                    issues.append(_build_issue(name, param, message, issue_type="cross_param"))

        mutex_match = re.search(r"不支持结合([A-Za-z0-9_\u4e00-\u9fff]+)条件使用", description)
        if mutex_match:
            refs = _resolve_param_references(mutex_match.group(1), params, current_name=name)
            if len(refs) >= 2:
                other = "+".join(refs[:2])
                other_present = all(not _is_empty(args.get(item)) for item in refs[:2])
            else:
                other = refs[0] if refs else mutex_match.group(1)
                other_present = not _is_empty(args.get(other))
            rule_key = tuple(sorted([name, other])) + ("mutex",)
            if rule_key not in seen:
                seen.add(rule_key)
                if not _is_empty(args.get(name)) and other_present:
                    message = f"`{name}` 与 `{other}` 不能同时使用"
                    issues.append(_build_issue(name, param, message, issue_type="cross_param"))
    deduped = []
    seen_messages = set()
    for item in issues:
        key = (item.get("name"), item.get("description"))
        if key in seen_messages:
            continue
        seen_messages.add(key)
        deduped.append(item)
    return deduped


def apply_default_params(
    api_meta,
    args,
    user_input="",
    coerce_param_value=None,
    common_page_defaults=None,
    max_page_size=200,
    page_size_param_names=None,
    page_index_param_names=None,
):
    normalized = dict(args or {})
    user_input = user_input or ""
    wants_all = any(keyword in user_input for keyword in ("所有", "全部", "全量"))
    param_map = {
        param["name"]: param
        for param in (api_meta or {}).get("params", [])
        if isinstance(param, dict) and param.get("name")
    }
    common_page_defaults = dict(common_page_defaults or {})
    page_size_param_names = tuple(page_size_param_names or ())
    page_index_param_names = tuple(page_index_param_names or ())
    coerce_param_value = coerce_param_value or (lambda name, value, value_type: value)

    for name, param in param_map.items():
        if name in normalized and normalized[name] not in (None, ""):
            normalized[name] = coerce_param_value(name, normalized[name], param["type"])
            continue
        if param.get("required") and param.get("default") is not None:
            normalized[name] = coerce_param_value(name, param.get("default"), param["type"])
            continue
        if param.get("required") and name in common_page_defaults:
            default_value = common_page_defaults[name]
            if wants_all and name in page_size_param_names:
                default_value = 100
            normalized[name] = coerce_param_value(name, default_value, param["type"])

    for page_size_key in page_size_param_names:
        if page_size_key not in normalized:
            continue
        value = _coerce_positive_int(normalized.get(page_size_key))
        if value is None:
            continue
        upper_bound = max_page_size
        desc = ((param_map.get(page_size_key) or {}).get("description") or "").strip()
        if desc:
            match = re.search(r"(?:最大|上限)\s*([0-9]{1,4})", desc)
            if match:
                try:
                    parsed = int(match.group(1))
                    if 1 <= parsed <= 2000:
                        upper_bound = min(upper_bound, parsed)
                except Exception:
                    pass
        normalized[page_size_key] = min(max(value, 1), upper_bound)

    for page_key in page_index_param_names:
        if page_key not in normalized:
            continue
        value = _coerce_positive_int(normalized.get(page_key))
        if value is not None:
            normalized[page_key] = value

    return normalized


def clean_args_by_schema(api_meta, args, coerce_param_value=None):
    allowed = {
        param["name"]: param
        for param in (api_meta or {}).get("params", [])
        if isinstance(param, dict) and param.get("name")
    }
    coerce_param_value = coerce_param_value or (lambda name, value, value_type: value)
    cleaned = {}
    for key, value in (args or {}).items():
        if key not in allowed:
            continue
        cleaned[key] = coerce_param_value(key, value, allowed[key]["type"])
    return cleaned


def validate_args_by_schema(api_meta, args, coerce_param_value=None):
    cleaned = clean_args_by_schema(api_meta, args, coerce_param_value=coerce_param_value)
    param_map = {
        param["name"]: param
        for param in (api_meta or {}).get("params", [])
        if isinstance(param, dict) and param.get("name")
    }
    issues = []
    for key, value in cleaned.items():
        param = param_map.get(key)
        if not param:
            continue
        issues.extend(_validate_single_param(key, value, param))
    issues.extend(_validate_cross_param_rules(api_meta, cleaned))
    deduped = []
    seen = set()
    for item in issues:
        key = (item.get("name"), item.get("description"), item.get("issue_type"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return cleaned, deduped


def find_missing_required_params(api_meta, args, common_page_defaults=None):
    common_page_defaults = dict(common_page_defaults or {})
    missing = []
    for param in (api_meta or {}).get("params", []):
        if not isinstance(param, dict) or not param.get("required"):
            continue
        name = param.get("name", "")
        if name in common_page_defaults:
            continue
        value = (args or {}).get(name)
        if value in (None, ""):
            missing.append({
                "name": name,
                "type": param.get("type", "string"),
                "description": param.get("description", ""),
            })
    return missing
