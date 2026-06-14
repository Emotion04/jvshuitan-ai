# -*- coding:utf-8 -*-
"""
结果追问路由器

职责：判断当前请求是否属于结果追问，并决定路由类型。
它只负责分流，不负责真正回答。

路由类型：
- recent_result_followup: 基于历史结果继续追问（分析、查找、解释、翻页、对比）
- api_query: 新的 API 查询请求
- general_chat: 普通聊天
- context_chat: 基于上下文的对话
- api_doc_lookup: 接口文档查询
- param_fill: 参数补全

设计原则：先看上下文，再看意图。
"""

from __future__ import annotations

import re
from typing import Any

# 路由类型常量
ROUTE_RESULT_FOLLOWUP = "recent_result_followup"
ROUTE_API_QUERY = "api_query"
ROUTE_GENERAL_CHAT = "general_chat"
ROUTE_CONTEXT_CHAT = "context_chat"
ROUTE_API_DOC = "api_doc_lookup"
ROUTE_PARAM_FILL = "param_fill"

# 结果追问子类型（由语义分类器输出）
FOLLOWUP_ANALYSIS = "result_analysis"
FOLLOWUP_LOOKUP = "result_lookup"
FOLLOWUP_FIELD_EXPLAIN = "field_explain"
FOLLOWUP_COMPARISON = "comparison"
FOLLOWUP_PAGINATION = "pagination_followup"


def _normalize_text(text: Any) -> str:
    return (text or "").strip()


def _has_result_context(recent_result, resolved_reference=None, session_state=None, conversation_context=None) -> bool:
    """检查是否存在可追问的结果上下文。"""
    if isinstance(resolved_reference, dict):
        if resolved_reference.get("api_result_id") or resolved_reference.get("message_id"):
            return True
    if isinstance(recent_result, dict):
        table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
        if table_data.get("headers") or table_data.get("rows"):
            return True
        if recent_result.get("api_url") or recent_result.get("tool_name"):
            return True
    if isinstance(session_state, dict):
        ref = session_state.get("current_result_ref") or {}
        if ref.get("api_result_id"):
            return True
    # 扩展：也检查对话上下文，支持非 API 场景下的追问
    if isinstance(conversation_context, list) and len(conversation_context) >= 2:
        return True
    return False


def _looks_like_result_followup(text: str, has_context: bool) -> bool:
    """基于语义特征判断是否像结果追问，而非简单关键词匹配。"""
    if not has_context:
        return False
    text = _normalize_text(text)
    if not text:
        return False

    # 短追问模式：继续、然后呢、下一页、翻页
    short_followup_patterns = [
        r"^(继续|然后|下一页|上一页|翻页|下翻|上翻|往后翻|往前翻|再往后|再往前|后面|前面|more|next)$",
        r"^(然后呢|还有吗|还有呢|之后呢|后面呢|前面呢|再然后|再之后)$",
        r"^(接着|接着看|往下|往上|继续看|继续查|再查|再看)$",
    ]
    for pattern in short_followup_patterns:
        if re.search(pattern, text):
            return True

    # 结果分析模式
    analysis_patterns = [
        r"(分析|总结|概括|归纳|评估).{0,4}(结果|数据|情况|一下|看看|这批|这次|这个|这份)",
        r"(结果|数据|情况|这批|这次|这个|这份).{0,4}(分析|总结|概括|归纳|评估)",
        r"(有什么|有啥|有没有|有无).{0,4}(规律|特征|特点|异常|问题|发现|趋势|变化|不同)",
        r"(看看|看下|帮我).{0,6}(规律|特征|特点|异常|趋势|分布|占比|统计|数据)",
        r"(正常|合理|有问题|有没有问题|对不对|靠不靠谱)",
        r"(讲解|解释|解读|说明).{0,4}(结果|数据|情况)",
        r"(重点|关键|核心).{0,2}(是什么|在哪|有哪些|是什么样)",
        r"(捋|理|梳理).{0,2}(一下|重点|结果|数据)",
    ]
    for pattern in analysis_patterns:
        if re.search(pattern, text):
            return True

    # 精确查找模式
    lookup_patterns = [
        r"第\s*\d+\s*(条|个|行|项)",
        r"(这条|那条|哪条|哪条|哪行|哪项)",
        r"(多少|几条|几行|几个|总数|一共|总共)",
        r"(按|按照|根据).{0,4}(筛选|过滤|排序|排列|分组|统计)",
        r"(只看|只要|仅看|仅要|只显示|筛选|过滤)",
        r"(最大|最小|最高|最低|最多|最少)",
        r"(哪一款|哪款|哪个|哪一个).{0,8}(最好|最高|最大|最多|最少|最低|最差)",
        r"(有哪些|有什么|都有哪些|列表|列出来|展示|显示)",
        r"(哪个|哪一个|哪位|哪家|哪间).{0,4}(最|更)",
        r"(下一页|上一页|翻到|跳到|第.{0,2}页)",
    ]
    for pattern in lookup_patterns:
        if re.search(pattern, text):
            return True

    # 字段解释模式
    field_explain_patterns = [
        r"(什么|啥|怎么|如何).{0,3}(意思|含义|理解|解释|定义)",
        r"(字段|参数|列|表头|返回).{0,2}(是什么|啥意思|什么意思|怎么理解|如何理解)",
        r"这个.{0,3}(是什么|代表什么|表示什么|什么含义|什么意思)",
        r"(什么叫|什么是).{0,4}(字段|参数|编码|编号|状态)",
        r"(字段|参数).{0,2}(说明|定义|描述|含义|用途)",
    ]
    for pattern in field_explain_patterns:
        if re.search(pattern, text):
            return True

    # 对比模式
    compare_patterns = [
        r"(对比|比较|相比|和上|跟上|和刚才|跟刚才|和之前|跟之前).{0,4}(结果|数据|轮|次)",
        r"(有什么|有没有|有何).{0,4}(变化|不同|差异|区别|变动)",
        r"(变了|改了|修改了|更新了|调整了)",
        r"(多了|少了|新增|新增了|减少|减少了)",
    ]
    for pattern in compare_patterns:
        if re.search(pattern, text):
            return True

    # 指标性追问（指向性明确但这种通常由上下文判断）
    if re.search(r"^(这个|那个|它|这些|那些|上面|刚才|之前|上次|上轮)", text):
        return True

    return False


def _looks_like_new_api_query(text: str) -> bool:
    """判断是否更像新的 API 查询而非结果追问。"""
    text = _normalize_text(text)
    if not text:
        return False

    # 包含明确的 API 路径
    if re.search(r"/open/[A-Za-z0-9_./-]+", text):
        return True

    # 明确的业务对象 + 查询动作（非结果追问的方式）
    new_query_patterns = [
        r"(查|查询|搜索|帮我查|帮我查询).{0,2}(所有|全部|全量).{0,2}(店铺|商品|订单|库存|仓库|物流|供应商|用户)",
        r"(店铺|商品|订单|库存|仓库|物流|供应商|用户).{0,2}(列表|清单|信息|资料|档案|数据)",
        r"(帮我|我要|我想|需要).{0,4}(查|查一下|查询|搜索|找|找到|获取).{0,2}(店铺|商品|订单|库存)",
        r"(新增|创建|上传|同步|更新|修改|删除).{0,2}(店铺|商品|订单|库存|仓库|物流|供应商)",
    ]
    for pattern in new_query_patterns:
        if re.search(pattern, text):
            return True

    return False


def _looks_like_general_chat(text: str) -> bool:
    """判断是否像普通聊天。"""
    text = _normalize_text(text)
    if not text:
        return True

    chat_patterns = [
        r"^(你好|您好|hi|hello|hey|嗨|在吗|在不|在不在)$",
        r"^(谢谢|多谢|感谢|thanks|thank|3q)$",
        r"^(再见|拜拜|bye|回头见|下次|88)$",
        r"^(好的|ok|行|可以|没问题|收到|明白|知道了|懂了|了解了)$",
        r"^(你是|你是谁|你叫什么|你是谁啊|你能干什么|你会什么|你有什么功能|帮助|help|怎么用|怎么玩|使用说明)",
        r"^(哈哈|嘿嘿|呵呵|嗯|哦|噢|啊|哎)$",
    ]
    for pattern in chat_patterns:
        if re.search(pattern, text):
            return True

    return False


def _looks_like_api_doc_question(text: str) -> bool:
    """判断是否像 API 文档查询。"""
    text = _normalize_text(text)
    if not text:
        return False
    doc_terms = (
        "api是什么", "API是什么", "什么api", "什么API", "什么接口", "接口是什么",
        "有哪些接口", "接口有哪些", "api有哪些", "API有哪些", "api 路径", "API 路径",
        "接口路径", "文档里", "入参", "出参", "参数有哪些", "怎么调用", "调用方式",
        "对应接口", "对应的api", "对应的API",
    )
    return any(term in text for term in doc_terms)


def route(
    user_input: str,
    recent_result: dict[str, Any] | None = None,
    resolved_reference: dict[str, Any] | None = None,
    session_state: dict[str, Any] | None = None,
    conversation_context: list[dict[str, str]] | None = None,
    selected_api: dict[str, Any] | None = None,
    pending_missing_params: list[dict[str, Any]] | None = None,
    force_mode: str = "auto",
) -> dict[str, Any]:
    """
    结果追问路由器主入口。

    返回格式：
    {
        "route_type": "recent_result_followup" | "api_query" | "general_chat" | ...,
        "reason": "路由原因说明",
        "has_result_context": bool,  # 是否存在可追问的结果上下文
    }
    """
    force_mode = (force_mode or "auto").strip().lower()
    user_input = _normalize_text(user_input)
    conversation_context = conversation_context or []
    has_context = _has_result_context(recent_result, resolved_reference, session_state)

    # 强制模式优先
    if force_mode == "api":
        if selected_api and isinstance(selected_api, dict):
            return {"route_type": ROUTE_API_QUERY, "reason": "用户手动切换到 API 模式，直接执行已选接口", "has_result_context": has_context}
        return {"route_type": ROUTE_API_QUERY, "reason": "用户手动切换到 API 模式", "has_result_context": has_context}
    if force_mode == "chat":
        return {"route_type": ROUTE_GENERAL_CHAT, "reason": "用户手动切换到聊天模式", "has_result_context": has_context}

    # 参数补全检查
    if pending_missing_params:
        return {"route_type": ROUTE_PARAM_FILL, "reason": "存在待补全参数", "has_result_context": has_context}

    # 普通聊天检查
    if _looks_like_general_chat(user_input):
        return {"route_type": ROUTE_GENERAL_CHAT, "reason": "看起来像普通聊天/打招呼", "has_result_context": has_context}

    # API 文档查询检查
    if _looks_like_api_doc_question(user_input):
        return {"route_type": ROUTE_API_DOC, "reason": "用户在问接口文档相关问题", "has_result_context": has_context}

    # 核心决策：有结果上下文 + 结果追问特征 → 结果追问
    # 但如果用户明确提出新的 API 查询，则走 API 查询
    if _looks_like_new_api_query(user_input):
        return {"route_type": ROUTE_API_QUERY, "reason": "用户表达了明确的 API 查询意图", "has_result_context": has_context}

    if has_context and _looks_like_result_followup(user_input, has_context):
        return {"route_type": ROUTE_RESULT_FOLLOWUP, "reason": "当前存在可追问的结果上下文，且用户输入匹配追问特征", "has_result_context": True}

    # 有上下文但没匹配追问模式 → 可能是基于上下文的继续对话
    if has_context and conversation_context:
        # 检查是否在延续对话
        dialogue_text = " ".join([
            msg.get("content", "")
            for msg in conversation_context[-4:]
            if isinstance(msg, dict) and msg.get("content")
        ])
        if any(term in user_input for term in ("刚才", "上面", "之前", "上次", "这个", "那个", "它", "这些", "那些")):
            if "刚才" in dialogue_text or "上面" in dialogue_text or "之前" in dialogue_text:
                return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "用户引用上下文继续对话", "has_result_context": has_context}

    # API 查询特征检查
    api_query_terms = (
        "查询", "查一下", "查下", "调用", "接口", "API", "上传", "新增", "创建", "更新", "删除", "同步",
        "店铺", "商品", "用户", "仓库", "物流", "供应商", "分销商", "分页", "参数", "筛选", "翻页",
        "sku", "SKU", "类目", "分类", "库存", "资料", "列表", "编码", "编号",
    )
    if any(term.lower() in user_input.lower() for term in api_query_terms):
        return {"route_type": ROUTE_API_QUERY, "reason": "用户表达了 API 查询意图", "has_result_context": has_context}

    # 默认：上下文对话或普通聊天
    if has_context:
        return {"route_type": ROUTE_CONTEXT_CHAT, "reason": "有结果上下文但未检测到明确追问或查询意图", "has_result_context": True}
    return {"route_type": ROUTE_GENERAL_CHAT, "reason": "未识别到明确意图，默认按普通聊天处理", "has_result_context": False}
