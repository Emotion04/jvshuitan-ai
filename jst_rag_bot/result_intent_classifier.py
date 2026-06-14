# -*- coding:utf-8 -*-
"""
语义意图分类器

职责：结合上下文与用户文本，判断追问的具体意图类型。

输出分类标签：
- result_analysis: 分析类追问（总结、规律、异常、趋势、分布）
- result_lookup: 精确查找类追问（第几条、多少条、筛选、排序、翻页）
- field_explain: 字段解释类追问（某个字段/列/参数的含义）
- comparison: 对比类追问（和上一轮/另一个结果对比）
- pagination_followup: 翻页/续查（下一页、翻页、继续、往后看）
- general_chat: 普通聊天
- api_query: 新的 API 查询请求

设计原则：规则 + 轻量语义判断，不依赖 LLM 即可完成分类。
"""

from __future__ import annotations

import re
from typing import Any


INTENT_ANALYSIS = "result_analysis"
INTENT_LOOKUP = "result_lookup"
INTENT_FIELD_EXPLAIN = "field_explain"
INTENT_COMPARISON = "comparison"
INTENT_PAGINATION = "pagination_followup"
INTENT_GENERAL_CHAT = "general_chat"
INTENT_API_QUERY = "api_query"


def _normalize(text: Any) -> str:
    return (text or "").strip()


def _has_result_context(recent_result, resolved_reference=None) -> bool:
    if isinstance(resolved_reference, dict):
        if resolved_reference.get("api_result_id") or resolved_reference.get("message_id"):
            return True
    if isinstance(recent_result, dict):
        table_data = recent_result.get("table_data") if isinstance(recent_result.get("table_data"), dict) else {}
        if table_data.get("headers") or table_data.get("rows"):
            return True
        if recent_result.get("api_url") or recent_result.get("tool_name"):
            return True
    return False


def _score_analysis(text: str) -> float:
    """返回分析意图的匹配分数。"""
    score = 0.0
    patterns = {
        1.0: [
            r"(分析|总结|概括|归纳|评估).{0,3}(结果|数据|情况|一下|看看|这批|这次|这个)",
            r"(结果|数据|情况|这批|这次|这个).{0,3}(分析|总结|概括|归纳|评估)",
            r"(有什么|有没有).{0,2}(规律|特征|特点|异常|趋势|发现|模式)",
            r"(正常|合理|有问题|有没有问题|对不对|靠不靠谱)",
            r"(讲|说|解释).{0,2}(这批|这次|结果|数据).{0,2}(怎么样|如何|什么情况)",
            r"(重点|关键|核心).{0,2}(是什么|在哪|有哪些)",
            r"(捋|理|梳理|讲).{0,2}(一下.{0,2})?(重点|结果|数据|情况|整体)",
            r"(异常|不寻常|奇怪|不对劲|不一样)",
            r"(分布|占比|比例|数量分布|主要分布)",
            r"(看出来|看得出|能看出).{0,2}(什么|啥)",
        ],
        0.7: [
            r"(总结|概括|归纳|汇总|摘要)",
            r"(规律|特征|特点|趋势|模式)",
            r"(正常|合理|异常|问题)",
            r"(整体|总体|全局|大致).{0,2}(情况|状况|表现)",
            r"(深入|详细|具体).{0,2}(分析|解读|讲解)",
        ],
        0.4: [
            r"(怎么看|如何看|怎么理解)",
            r"(评价|判断|评估)",
            r"(结论|看法|意见|建议)",
        ],
    }
    for weight, pattern_list in patterns.items():
        for pattern in pattern_list:
            if re.search(pattern, text):
                score += weight
    return min(score, 3.0)


def _score_lookup(text: str) -> float:
    """返回精确查找意图的匹配分数。"""
    score = 0.0
    patterns = {
        1.0: [
            r"第\s*\d+\s*(条|个|行|项)",
            r"(多少|几条|几行|几个|总数|一共|总共)",
            r"(按|按照|根据).{0,3}(筛选|过滤|排序|排列)",
            r"(只看|只要|仅看|仅要|只显示).{0,3}(的|为|是)",
            r"(最大|最小|最高|最低|最多|最少).{0,2}的?",
            r"(哪一款|哪款|哪个|哪一个).{0,8}(最好|最高|最大|最多|最少|最低|最差)",
            r"(下一页|上一页|翻到|跳到|第.{0,2}页)",
            r"(继续|然后|往后|往前).{0,2}(翻|看|查|显示)",
            r"(列表|列出来|展示|显示|列出).{0,2}(所有|全部|每个|各个)",
            r"(有哪些|有什么|都有哪些|都有什么)",
            r"(哪个|哪一个|哪位|哪家|哪间).{0,2}(是|为)",
        ],
        0.7: [
            r"(筛选|过滤|排序|分组|统计).{0,2}(一下|结果|数据)",
            r"(查|查下|查一下).{0,2}(这条|那条|哪条|具体)",
            r"第.{0,2}(到|至|~|-).{0,2}(条|行|个|项)",
            r"(往前|往后|向上|向下).{0,2}(翻|查看|滚动)",
            r"(更少|更小|更低|更多|更大|更高)",
        ],
        0.4: [
            r"(搜索|检索|查找|找到).{0,2}(具体|某个|特定|指定)",
            r"(精确|准确).{0,2}(查找|搜索|查询)",
            r"(定位|找到|锁定).{0,2}(这条|那个|某个)",
        ],
    }
    for weight, pattern_list in patterns.items():
        for pattern in pattern_list:
            if re.search(pattern, text):
                score += weight
    return min(score, 3.0)


def _score_field_explain(text: str) -> float:
    """返回字段解释意图的匹配分数。"""
    score = 0.0
    patterns = {
        1.0: [
            r"(什么|啥|怎么|如何).{0,2}(意思|含义|理解|解释)",
            r"(字段|参数|列|表头|返回).{0,2}(是什么|啥意思|什么意思|怎么理解)",
            r"(什么叫|什么是).{0,3}(字段|参数|编码|编号|状态)",
            r"(字段|参数).{0,2}(说明|定义|描述|含义|用途)",
            r"这个.{0,2}(是什么|代表什么|表示什么|什么含义)",
            r"(授权|状态|编码|编号|ID|id).{0,2}(什么|怎么|如何).{0,2}(意思|理解|解释|定义)",
        ],
        0.7: [
            r"(解释|说明).{0,2}(一下.{0,2})?(这个|字段|参数|意思)",
            r"(不懂|不理解|没看懂|没明白).{0,2}(这个|字段|参数|值)",
            r"(为什么|为啥).{0,2}(叫|叫这个|是这个|是这)",
        ],
        0.4: [
            r"(字段|参数).{0,2}(名|名称|含义|值)",
            r"(表头|列名|字段名).{0,2}(是|有|包括|包含)",
        ],
    }
    for weight, pattern_list in patterns.items():
        for pattern in pattern_list:
            if re.search(pattern, text):
                score += weight
    return min(score, 3.0)


def _score_comparison(text: str) -> float:
    """返回对比意图的匹配分数。"""
    score = 0.0
    patterns = {
        1.0: [
            r"(对比|比较|相比|和上|跟上|和刚才|跟刚才|和之前|跟之前).{0,3}(结果|数据|轮|次)",
            r"(有什么|有没有|有何).{0,2}(变化|不同|差异|区别|变动)",
            r"(变了|改了|修改了|更新了|调整了).{0,2}(什么|哪些|哪里|哪儿)",
            r"(多了|少了|新增|新增了|减少|减少了).{0,2}(什么|哪些|哪里|记录|数据)",
            r"(和|跟|与).{0,2}(上一轮|上一次|上回|刚才|之前).{0,2}(比|对比|比较|相比)",
        ],
        0.7: [
            r"(变化|变动|差异|不同).{0,2}(在哪|在哪里|是什么|有哪些)",
            r"(区别|差别|区分).{0,2}(在哪|是什么|有哪些)",
            r"(保持一致|一致|相同|不一样|不一致)",
        ],
        0.4: [
            r"(这次|这回|本次).{0,2}(结果|数据|查询).{0,2}(和|跟|与)",
            r"(上次|上回|上一轮|之前).{0,2}(结果|数据|查询)",
        ],
    }
    for weight, pattern_list in patterns.items():
        for pattern in pattern_list:
            if re.search(pattern, text):
                score += weight
    return min(score, 3.0)


def _score_pagination(text: str) -> float:
    """返回翻页/续查意图的匹配分数。"""
    score = 0.0
    patterns = {
        1.0: [
            r"^(继续|然后|下一页|上一页|翻页|下翻|上翻|往后翻|往前翻|再往后|再往前|后面|前面|more|next)$",
            r"^(然后呢|还有吗|还有呢|之后呢|后面呢|前面呢|再然后|再之后)$",
            r"^(接着|接着看|往下|往上|继续看|继续查|再查|再看|再查下|再看看)$",
            r"(下一页|上一页|翻页|下翻|上翻|第.{0,2}页)",
            r"(继续|接着).{0,2}(翻|看|查|显示|加载|读取)",
        ],
        0.7: [
            r"(后面|前面|之前|之后).{0,2}(还有|是不是还有|有没有)",
            r"(更早|更晚|更前|更后).{0,2}(数据|结果|记录)",
            r"(往前|往后).{0,2}(看|查|翻|浏览|查看)",
        ],
        0.4: [
            r"(加载|显示|查看).{0,2}(更多|后面|前面|之前|之后)",
            r"(补充|追加|继续).{0,2}(加载|查看|显示)",
        ],
    }
    for weight, pattern_list in patterns.items():
        for pattern in pattern_list:
            if re.search(pattern, text):
                score += weight
    return min(score, 3.0)


def _score_api_query(text: str) -> float:
    """返回新 API 查询意图的匹配分数。"""
    score = 0.0
    if re.search(r"/open/[A-Za-z0-9_./-]+", text):
        return 3.0
    patterns = {
        1.0: [
            r"(查|查询|搜索|帮我查|帮我查询).{0,2}(所有|全部|全量).{0,2}(店铺|商品|订单|库存|仓库|物流|供应商|用户)",
            r"(店铺|商品|订单|库存|仓库|物流|供应商|用户).{0,2}(列表|清单|信息|资料|档案)",
            r"(帮我|我要|我想|需要).{0,3}(查|查询|搜索|找|获取).{0,2}(店铺|商品|订单|库存)",
            r"(新增|创建|上传|同步|更新|修改|删除).{0,2}(店铺|商品|订单|库存|仓库|物流)",
        ],
        0.7: [
            r"(查|查询|搜索|获取|请求).{0,2}(店铺|商品|订单|库存|仓库|物流|供应商|用户)",
            r"(店铺|商品|订单|库存|仓库|物流|供应商|用户).{0,2}(查询|搜索|请求)",
        ],
    }
    for weight, pattern_list in patterns.items():
        for pattern in pattern_list:
            if re.search(pattern, text):
                score += weight
    return min(score, 3.0)


def classify(
    user_input: str,
    recent_result: dict[str, Any] | None = None,
    resolved_reference: dict[str, Any] | None = None,
    has_result_context: bool | None = None,
) -> dict[str, Any]:
    """
    语义意图分类器主入口。

    返回格式：
    {
        "intent_type": "result_analysis" | "result_lookup" | ...,
        "reason": "分类原因",
        "confidence": 0.0 ~ 1.0,  # 置信度
        "scores": {...},  # 各意图得分
    }
    """
    text = _normalize(user_input)
    if has_result_context is None:
        has_result_context = _has_result_context(recent_result, resolved_reference)

    if not text:
        return {
            "intent_type": INTENT_GENERAL_CHAT,
            "reason": "空输入",
            "confidence": 1.0,
            "scores": {},
        }

    scores = {
        INTENT_ANALYSIS: _score_analysis(text),
        INTENT_LOOKUP: _score_lookup(text),
        INTENT_FIELD_EXPLAIN: _score_field_explain(text),
        INTENT_COMPARISON: _score_comparison(text),
        INTENT_PAGINATION: _score_pagination(text),
        INTENT_API_QUERY: _score_api_query(text),
    }

    # 如果没有结果上下文，不应分类为结果追问类型（除非明确为 API 查询）
    if not has_result_context:
        non_followup_scores = {
            INTENT_API_QUERY: scores[INTENT_API_QUERY],
        }
        if scores[INTENT_API_QUERY] > 0.5:
            return {
                "intent_type": INTENT_API_QUERY,
                "reason": "无结果上下文，且用户表达了 API 查询意图",
                "confidence": min(scores[INTENT_API_QUERY] / 3.0, 1.0),
                "scores": scores,
            }
        return {
            "intent_type": INTENT_GENERAL_CHAT,
            "reason": "无结果上下文，无法判断为结果追问",
            "confidence": 0.8,
            "scores": scores,
        }

    # 有结果上下文时，选择得分最高的意图
    max_score = max(scores.values()) if scores else 0

    if max_score < 0.5:
        # 得分太低，可能是普通对话或模糊意图
        return {
            "intent_type": INTENT_GENERAL_CHAT,
            "reason": "各意图得分均较低，可能为普通对话",
            "confidence": 0.6,
            "scores": scores,
        }

    # 找出最高分意图
    best_intent = max(scores, key=scores.get)
    top_scores = sorted(scores.items(), key=lambda x: -x[1])
    confidence = min(max_score / 3.0, 1.0)

    # 如果最高分和第二高分接近，降低置信度
    if len(top_scores) >= 2 and top_scores[1][1] > 0 and top_scores[0][1] - top_scores[1][1] < 0.5:
        confidence = min(confidence, 0.7)

    # 特殊场景：对比意图优先于分析（如果同时出现）
    if scores[INTENT_COMPARISON] >= 1.0 and best_intent == INTENT_ANALYSIS:
        best_intent = INTENT_COMPARISON

    reason_map = {
        INTENT_ANALYSIS: "用户询问结果的分析性特征（规律、异常、趋势、分布）",
        INTENT_LOOKUP: "用户在结果中进行精确查找（筛选、排序、定位、计数）",
        INTENT_FIELD_EXPLAIN: "用户在询问字段或返回值的含义",
        INTENT_COMPARISON: "用户在对比当前结果与历史结果",
        INTENT_PAGINATION: "用户在请求翻页或继续加载更多数据",
        INTENT_API_QUERY: "用户发起新的 API 查询请求",
        INTENT_GENERAL_CHAT: "普通对话或模糊意图",
    }

    return {
        "intent_type": best_intent,
        "reason": reason_map.get(best_intent, ""),
        "confidence": confidence,
        "scores": scores,
    }
