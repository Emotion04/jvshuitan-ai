# -*- coding:utf-8 -*-
import json
import asyncio
from config import OLLAMA_MODEL
from assistant_service import direct_api_test, handle_user_query


def print_divider():
    print("-" * 60)


async def main():
    print_divider()
    print(f"  聚水潭API智能助手 (Ollama {OLLAMA_MODEL}) — Tool Calling")
    print_divider()
    print("  输入自然语言查询，例如：")
    print("    - 查询所有店铺")
    print("    - 查第1页店铺，每页10条")
    print("    - 查询用户列表")
    print("  输入 /exit 退出")
    print("  输入 /api 接口路径 直接测试API（跳过模型）")
    print_divider()
    conversation_context = []
    memory_notes = []

    def remember(note):
        if not note:
            return
        filtered = [item for item in memory_notes if item != note]
        filtered.append(note)
        memory_notes[:] = filtered[-6:]

    while True:
        try:
            user_input = input("\n>> 请输入：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if not user_input:
            continue

        if user_input.lower() in ("/exit", "exit"):
            print("再见！")
            break

        if user_input.startswith("/api"):
            parts = user_input.split(maxsplit=1)
            if len(parts) < 2:
                print("用法: /api /open/shops/query")
                continue
            api_url = parts[1].strip()
            print(f"\n[直接测试] 调用 {api_url}，参数使用默认值")
            result = await direct_api_test(api_url)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            continue

        print("\n[思考中] 模型正在分析并调用工具...")
        response = await handle_user_query(
            user_input,
            conversation_context=conversation_context,
            memory_notes=memory_notes,
        )

        tool_calls = response.get("tool_calls_made", [])
        assistant_summary = response.get("analysis", "").strip()
        if len(assistant_summary) > 220:
            assistant_summary = assistant_summary[:217] + "..."
        if not assistant_summary:
            assistant_summary = f"已调用 {response.get('api_url') or response.get('tool_name') or '相关接口'}。"
        conversation_context.extend([
            {"role": "user", "content": user_input[:300]},
            {"role": "assistant", "content": assistant_summary},
        ])
        conversation_context = conversation_context[-12:]
        if any(keyword in user_input for keyword in ("所有", "全部", "全量")):
            remember("用户近期倾向查询全量数据，若接口文档存在 page_size 最大值则优先按最大值请求。")
        if response.get("api_url"):
            remember(f"最近一次成功匹配的接口是 {response['api_url']}。")

        if tool_calls:
            for tc in tool_calls:
                print(f"\n[工具调用] {tc['name']}")
                print(f"  参数: {json.dumps(tc['args'], ensure_ascii=False)}")
                print(f"  返回码: {tc['result'].get('code')}")

        print()
        print_divider()
        print(response.get("analysis", "暂无结果"))
        print_divider()

        if response.get("error"):
            print(f"  ⚠ {response['error']}")


if __name__ == "__main__":
    asyncio.run(main())
