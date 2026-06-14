# -*- coding:utf-8 -*-
import json
import asyncio
import re
import importlib
from decimal import Decimal

from evaluation_samples import record_runtime_sample
from jst_api import jst_api_call
from result_analysis_service import analyze as analyze_result
from result_query_service import build_result_query_trace
import llm_service


async def direct_api_test(api_url): 
    return await jst_api_call(api_url, {"page_index": 1, "page_size": 10})


def _get_llm_service():
    module = llm_service
    if getattr(module, "_DEBUG", False):
        module = importlib.reload(module)
    return module


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return str(value)


def _safe_json_dumps(value, **kwargs):
    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("default", _json_default)
    return json.dumps(value, **kwargs)


def _normalize_analysis_items(value):
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _enrich_table_analysis(table_data, user_input="", analysis_text="", api_url="", tool_name=""):
    if not isinstance(table_data, dict):
        return table_data
    headers = table_data.get("headers") if isinstance(table_data.get("headers"), list) else []
    rows = table_data.get("rows") if isinstance(table_data.get("rows"), list) else []
    if not headers or not rows:
        return table_data

    enriched = dict(table_data)
    legacy_items = _normalize_analysis_items(enriched.get("analysis"))
    # 保留 column_keys，分析引擎需要它做英文→中文 key 映射
    column_keys = table_data.get("column_keys")
    structured = analyze_result(
        user_input,
        recent_result={
            "api_url": api_url or tool_name,
            "tool_name": tool_name,
            "total_rows": len(rows),
            "table_data": {
                "headers": headers,
                "rows": rows,
                "column_keys": column_keys,
            },
        },
    )

    structured_text = str(structured.get("summary_text") or structured.get("analysis_text") or "").strip()
    raw_summary_text = str(analysis_text or "").strip()
    summary_text = structured_text or raw_summary_text
    if structured_text and raw_summary_text and raw_summary_text not in structured_text:
        short_raw_summary = raw_summary_text[:220].strip()
        if short_raw_summary and short_raw_summary not in structured_text:
            summary_text = structured_text + "\n\n查询说明：" + short_raw_summary
    insight_items = []
    analysis_context = structured.get("analysis_context") if isinstance(structured.get("analysis_context"), dict) else {}
    if isinstance(analysis_context.get("insights"), list):
        insight_items.extend(_normalize_analysis_items(analysis_context.get("insights")))
    insight_items.extend(legacy_items)

    deduped_items = []
    seen = set()
    for item in insight_items:
        if item in seen:
            continue
        seen.add(item)
        deduped_items.append(item)

    if summary_text:
        enriched["analysis_text"] = summary_text
    if deduped_items:
        enriched["analysis_insights"] = deduped_items
        enriched["analysis"] = deduped_items
    elif summary_text and "analysis" not in enriched:
        enriched["analysis"] = [summary_text]
    # 传递结构化字段给前端渲染
    if structured.get("analysis_overview"):
        enriched["analysis_overview"] = structured["analysis_overview"]
    if structured.get("analysis_amount"):
        enriched["analysis_amount"] = structured["analysis_amount"]
    if structured.get("analysis_suggestions"):
        enriched["analysis_suggestions"] = structured["analysis_suggestions"]
    return enriched


def _build_biz_summary(tool_calls):
    valid_calls = [call for call in (tool_calls or []) if isinstance(call, dict)]
    if not valid_calls:
        return {}

    if len(valid_calls) == 1:
        return dict(valid_calls[0].get("args", {}) or {})

    summary = {
        "multi_call": True,
        "call_count": len(valid_calls),
        "calls": [dict(call.get("args", {}) or {}) for call in valid_calls],
    }

    page_index_list = []
    for args in summary["calls"]:
        page_value = args.get("page_index", args.get("current_page", args.get("page_num")))
        if isinstance(page_value, int) and page_value not in page_index_list:
            page_index_list.append(page_value)

    if page_index_list:
        summary["page_index_list"] = page_index_list

    last_args = summary["calls"][-1] if summary["calls"] else {}
    if "page_size" in last_args:
        summary["page_size"] = last_args["page_size"]

    return summary


def _trim_text(value, limit=200):
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _summarize_api_result(result, row_limit=3):
    payload = result if isinstance(result, dict) else {}
    data = payload.get("data", {}) if isinstance(payload.get("data", {}), dict) else {}
    summary = {
        "code": payload.get("code"),
        "msg": payload.get("msg", ""),
        "data": {},
    }
    if payload.get("request_id"):
        summary["request_id"] = payload.get("request_id")

    # Preserve common pagination/meta fields for step-2 inspection.
    for key in (
        "has_next",
        "page_index",
        "page_size",
        "current_page",
        "page_num",
        "page_no",
        "pages",
        "total",
        "total_count",
        "total_rows",
    ):
        value = data.get(key)
        if value not in (None, "", [], {}):
            summary["data"][key] = value

    list_key = None
    list_rows = None
    for key in ("datas", "items", "rows", "list", "inventorys", "supplier_vos", "channel_vos", "sku_list", "data_list", "result_list"):
        value = data.get(key)
        if isinstance(value, list):
            list_key = key
            list_rows = value
            break

    if list_key is not None:
        rows = [row for row in (list_rows or []) if isinstance(row, dict)]
        summary["data"][list_key] = rows[:row_limit]
        summary["data"][f"{list_key}_count"] = len(list_rows or [])
        summary["data"][f"{list_key}_truncated"] = len(list_rows or []) > row_limit
        return summary

    # Fall back to a compact scalar/object summary.
    scalar_count = 0
    for key, value in data.items():
        if key in summary["data"]:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            summary["data"][key] = _trim_text(value, 120) if isinstance(value, str) else value
            scalar_count += 1
        elif isinstance(value, dict) and scalar_count < 6:
            summary["data"][key] = {
                inner_key: (_trim_text(inner_value, 80) if isinstance(inner_value, str) else inner_value)
                for inner_key, inner_value in list(value.items())[:8]
                if isinstance(inner_value, (str, int, float, bool)) or inner_value is None
            }
            scalar_count += 1
        if scalar_count >= 8:
            break
    return summary


def _sanitize_tool_calls_for_transport(tool_calls):
    sanitized = []
    for call in tool_calls or []:
        if not isinstance(call, dict):
            continue
        sanitized.append({
            "name": call.get("name", ""),
            "api_path": call.get("api_path", ""),
            "args": dict(call.get("args", {}) or {}),
            "result": _summarize_api_result(call.get("result", {}) or {}),
        })
    return sanitized


async def handle_user_query(user_input, conversation_context=None, memory_notes=None, recent_result=None, force_mode="auto"):
    llm = _get_llm_service()
    result = await llm.chat_with_tools(
        user_input,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        recent_result=recent_result,
        force_mode=force_mode,
    )

    tool_calls = result.get("tool_calls_made", [])
    last_call = tool_calls[-1] if tool_calls else None

    api_url = ""
    tool_name = ""
    if last_call:
        tool_name = last_call.get("name", "") or ""
        api_url = last_call.get("api_path", "") or tool_name
    elif result.get("requires_user_input"):
        tool_name = result.get("pending_tool_name", "") or ""
        api_url = result.get("pending_api_url", "") or tool_name
    combined_result = llm.build_combined_api_result(tool_calls) if tool_calls else {}
    combined_result_summary = _summarize_api_result(combined_result) if last_call else {}
    transport_tool_calls = _sanitize_tool_calls_for_transport(tool_calls)
    table_data = result.get("table_data")  # text2sql may provide pre-built table_data
    if not table_data:
        table_data = llm.build_table_payload_from_tool_calls(
            tool_calls,
            user_input=user_input,
        ) if last_call else None

    analysis_text = (result.get("content") or "").strip()
    if not analysis_text:
        analysis_text = _build_empty_answer_fallback(user_input)
    if table_data:
        table_data = _enrich_table_analysis(
            table_data,
            user_input=user_input,
            analysis_text=analysis_text,
            api_url=api_url,
            tool_name=tool_name,
        )
    result_query_trace = {}
    if result.get("route_type") == "recent_result_followup" and isinstance(recent_result, dict):
        result_query_trace = build_result_query_trace(user_input, recent_result=recent_result)

    last_result_data_source = (last_call.get("result") or {}).get("data_source", "") if last_call else ""
    if not last_result_data_source and tool_calls:
        for tc in reversed(tool_calls):
            ds = (tc.get("result") or {}).get("data_source", "")
            if ds:
                last_result_data_source = ds
                break

    response_payload = {
        "user_input": user_input,
        "api_url": api_url,
        "tool_name": tool_name,
        "route_type": result.get("route_type", ""),
        "route_reason": result.get("route_reason", ""),
        "suggested_mode": result.get("suggested_mode", ""),
        "semantic": result.get("semantic", {}) or (result.get("plan", {}) if isinstance(result.get("plan"), dict) else {}).get("semantic", {}),
        "biz": _build_biz_summary(tool_calls),
        "biz_text": _safe_json_dumps(_build_biz_summary(tool_calls), indent=2),
        "result": combined_result_summary if last_call else {},
        "result_text": _safe_json_dumps(combined_result_summary if last_call else {}, indent=2),
        "analysis": analysis_text,
        "table_data": table_data,
        "error": "",
        "tool_calls_made": transport_tool_calls,
        "no_match_found": bool(result.get("no_match_found")),
        "requires_api_selection": bool(result.get("requires_api_selection")),
        "api_candidates": result.get("api_candidates", []),
        "selected_api": result.get("selected_api", {}),
        "requires_user_input": bool(result.get("requires_user_input")),
        "missing_required_params": result.get("missing_required_params", []),
        "result_query_trace": result_query_trace,
        "data_source": last_result_data_source,
    }
    record_runtime_sample(user_input, response_payload)
    return response_payload


def _chunk_text(text, size=120):
    text = text or ""
    for i in range(0, len(text), size):
        yield text[i:i + size]


def _build_partial_progress_text(call_index, result):
    data = result.get("data", {}) if isinstance(result, dict) else {}
    page = data.get("page", {}) if isinstance(data, dict) else {}
    if isinstance(page, dict):
        current_page = (
            page.get("_current_page")
            or page.get("current_page")
            or page.get("page_index")
            or page.get("index")
        )
        total_pages = page.get("pages") or page.get("total_pages")
        if isinstance(current_page, int) and isinstance(total_pages, int) and total_pages > 1:
            return f"已获取第 {call_index} 次调用结果（第 {current_page}/{total_pages} 页），正在继续汇总数据..."
    return f"已获取第 {call_index} 次调用结果，正在继续汇总数据..."


def _build_empty_answer_fallback(user_input):
    text = (user_input or "").strip()
    if not text:
        return "我在呢，你想问什么？"
    if len(text) <= 16 and re.fullmatch(r"(请问)+", text):
        return "我在呢。你想问聚水潭哪块？比如查订单、库存、商品还是店铺？"
    if len(text) <= 16 and re.fullmatch(r"[，。！？、\s]+", text):
        return "我在呢。你可以把问题补充具体一点，我就能接着帮你处理。"
    if len(text) <= 20 and re.fullmatch(r"[\u4e00-\u9fff]+", text):
        return f"收到“{text}”。你是想咨询聚水潭哪个功能？比如查店铺、查商品、查订单或看库存？"
    return "我在呢。你把需求再说具体一点（比如想查什么对象、用什么条件），我就能继续帮你。"


async def stream_user_query(user_input, event_callback, conversation_context=None, memory_notes=None, recent_result=None, selected_api=None, force_mode="auto"):
    """
    Streaming flow with tool calling:
      Stage 1: model thinks (may stream thinking text)
      Stage 2: tool execution (API call)
      Stage 3: model responds with analysis
    """
    analysis_chunks = []
    thinking_chunks = []
    current_stage = [1]
    api_call_counter = [0]
    max_intent_chars = 3500
    intent_emitted_chars = [0]
    partial_tool_calls = []

    async def emit(event_type, **payload):
        await event_callback({"type": event_type, **payload})

    async def on_content_chunk(chunk):
        if current_stage[0] == 1:
            if intent_emitted_chars[0] >= max_intent_chars:
                return
            thinking_chunks.append(chunk)
            intent_emitted_chars[0] += len(chunk or "")
            await emit("llm_chunk", stage="intent", chunk=chunk)
            return
        if current_stage[0] == 3:
            analysis_chunks.append(chunk)
            await emit("llm_chunk", stage="analysis", chunk=chunk)

    async def on_thinking_chunk(chunk):
        if intent_emitted_chars[0] >= max_intent_chars:
            return
        thinking_chunks.append(chunk)
        intent_emitted_chars[0] += len(chunk or "")
        await emit("llm_chunk", stage="intent", chunk=chunk)

    async def on_tool_call(func_name, api_path, arguments, result):
        current_stage[0] = 2
        api_call_counter[0] += 1
        data_source = (result or {}).get("data_source", "jst_api")
        source_label = "本地镜像" if data_source == "local_mirror" else "实时API"
        await emit("status", stage="api", message=f"正在调用: {func_name} ({source_label})")

        # Ensure we switch the UI to Step 2
        await emit("step_change", step=2)

        args_text = _safe_json_dumps(arguments or {}, indent=2)
        result_text = _safe_json_dumps(result or {}, indent=2)

        # Step 2: show API info summary
        api_summary = (
            f"第 {api_call_counter[0]} 次调用\n"
            f"API 路径: {api_path or func_name}\n"
            f"工具函数: {func_name}\n"
            f"数据来源: {source_label}"
        )
        await emit(
            "llm_chunk", stage="api_info",
            chunk=api_summary
        )
        # Step 2: show request parameters
        await emit(
            "llm_chunk", stage="api_args",
            chunk=args_text
        )
        # Step 2: show raw response JSON
        raw_result_summary = _safe_json_dumps(
            _summarize_api_result(result or {}),
            indent=2,
        )
        await emit(
            "llm_chunk", stage="api_raw_result",
            chunk=raw_result_summary
        )
        current_record = {
            "name": func_name,
            "api_path": api_path,
            "args": arguments or {},
            "result": result or {},
        }
        partial_tool_calls.append(current_record)
        llm = _get_llm_service()
        await emit(
            "api_result",
            api_url=api_path or func_name,
            tool_name=func_name,
            args=arguments or {},
            args_text=args_text,
            result=_summarize_api_result(result or {}),
            result_text=raw_result_summary,
            code=(result or {}).get("code", 999),
            table=llm.build_table_payload_from_tool_calls(
                partial_tool_calls,
                user_input=user_input,
            ),
            progress_text=_build_partial_progress_text(api_call_counter[0], result or {}),
            call_index=api_call_counter[0],
            data_source=data_source,
        )
        # After tool call, next Ollama response is the final analysis
        current_stage[0] = 3

    await emit("status", stage="intent", message="正在分析...")

    llm = _get_llm_service()
    result = await llm.chat_with_tools(
        user_input,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
        recent_result=recent_result,
        selected_api=selected_api,
        force_mode=force_mode,
        on_chunk=on_content_chunk,
        on_thinking_chunk=on_thinking_chunk,
        on_tool_call=on_tool_call
    )

    current_stage[0] = 3
    await emit("status", stage="analysis", message="正在整理结果")

    tool_calls = result.get("tool_calls_made", [])
    analysis_text = (result.get("content") or "").strip()
    if not analysis_text:
        analysis_text = _build_empty_answer_fallback(user_input)
    response_analysis_text = analysis_text
    if result.get("requires_api_selection") or result.get("route_type") == "api_doc_lookup":
        # For selection/doc lookup flows, the long explanatory text should
        # appear in the streamed "result" step only. The final response keeps
        # candidate cards and avoids repeating the same block again.
        response_analysis_text = ""
    last_call = tool_calls[-1] if tool_calls else {}
    tool_name = last_call.get("name", "") or result.get("pending_tool_name", "") or ""
    api_url = last_call.get("api_path", "") or result.get("pending_api_url", "") or tool_name
    combined_result = llm.build_combined_api_result(tool_calls) if tool_calls else {}
    combined_result_summary = _summarize_api_result(combined_result) if last_call else {}
    transport_tool_calls = _sanitize_tool_calls_for_transport(tool_calls)
    table_data = result.get("table_data")  # text2sql may provide pre-built table_data
    if not table_data:
        table_data = llm.build_table_payload_from_tool_calls(
            tool_calls,
            user_input=user_input,
        ) if last_call else None
    if table_data:
        table_data = _enrich_table_analysis(
            table_data,
            user_input=user_input,
            analysis_text=analysis_text,
            api_url=api_url,
            tool_name=tool_name,
        )

    result_query_trace = {}
    if result.get("route_type") == "recent_result_followup" and isinstance(recent_result, dict):
        result_query_trace = build_result_query_trace(user_input, recent_result=recent_result)

    # 提取数据来源
    last_result_data_source = (last_call.get("result") or {}).get("data_source", "")
    if not last_result_data_source and tool_calls:
        for tc in reversed(tool_calls):
            ds = (tc.get("result") or {}).get("data_source", "")
            if ds:
                last_result_data_source = ds
                break

    if analysis_text:
        streamed_intent = "".join(thinking_chunks).strip()
        streamed_analysis = "".join(analysis_chunks).strip()
        analysis_clean = (analysis_text or "").strip()
        already_streamed = False
        if streamed_analysis and analysis_clean == streamed_analysis:
            already_streamed = True
        if not tool_calls and streamed_intent and analysis_clean == streamed_intent:
            already_streamed = True
        if not already_streamed:
            await emit("llm_chunk", stage="analysis", chunk=analysis_text)

    await emit(
        "analysis_done",
        analysis=analysis_text,
        raw="".join(analysis_chunks),
        table=table_data,
        user_input=user_input,
        thinking_raw="".join(thinking_chunks),
        route_type=result.get("route_type", ""),
        route_reason=result.get("route_reason", ""),
        suggested_mode=result.get("suggested_mode", ""),
        no_match_found=bool(result.get("no_match_found")),
        requires_user_input=bool(result.get("requires_user_input")),
        missing_required_params=result.get("missing_required_params", []),
        requires_api_selection=bool(result.get("requires_api_selection")),
        api_candidates=result.get("api_candidates", []),
        result_query_trace=result_query_trace,
        data_source=last_result_data_source,
    )

    response = {
        "user_input": user_input,
        "api_url": api_url,
        "tool_name": tool_name,
        "route_type": result.get("route_type", ""),
        "route_reason": result.get("route_reason", ""),
        "suggested_mode": result.get("suggested_mode", ""),
        "biz": _build_biz_summary(tool_calls),
        "biz_text": _safe_json_dumps(_build_biz_summary(tool_calls), indent=2),
        "result": combined_result_summary if last_call else {},
        "result_text": _safe_json_dumps(combined_result_summary if last_call else {}, indent=2),
        "analysis": response_analysis_text,
        "analysis_raw": "".join(analysis_chunks),
        "thinking_raw": "".join(thinking_chunks),
        "table_data": table_data,
        "error": "",
        "tool_calls_made": transport_tool_calls,
        "no_match_found": bool(result.get("no_match_found")),
        "requires_api_selection": bool(result.get("requires_api_selection")),
        "api_candidates": result.get("api_candidates", []),
        "selected_api": result.get("selected_api", {}),
        "requires_user_input": bool(result.get("requires_user_input")),
        "missing_required_params": result.get("missing_required_params", []),
        "result_query_trace": result_query_trace,
        "data_source": last_result_data_source,
    }
    record_runtime_sample(user_input, response)

    await emit("final", response=response)
    return response
