#!/bin/bash
# ==========================================
# 聚水潭AI 性能补丁应用脚本
# 在 git merge upstream 后运行此脚本
# ==========================================
set -e

BOT_DIR="jst_rag_bot"

echo "=== 应用性能补丁 ==="

# ── jst_sync_service.py ──
echo "[1/4] jst_sync_service.py ..."
F="$BOT_DIR/jst_sync_service.py"

# 导入页级重试
sed -i 's/from jst_api import jst_api_call$/from jst_api import jst_api_call, jst_api_call_with_page_retry/' "$F"

# 所有 await jst_api_call( 替换为 page_retry 版本
sed -i 's/await jst_api_call(/await jst_api_call_with_page_retry(/g' "$F"

# 添加 import os
if ! grep -q "^import os$" "$F"; then
    sed -i 's/^import json$/import json\nimport os/' "$F"
fi

# INTER_SLICE_SLEEP = 0.0
sed -i 's/INTER_SLICE_SLEEP = 0\.0[0-9]*/INTER_SLICE_SLEEP = 0.0/' "$F"

# page_size 默认值: 50→500, 100→500
sed -i 's/page_size: int = 50,/page_size: int = 500,/g' "$F"
sed -i 's/page_size: int = 100,/page_size: int = 500,/g' "$F"

# max_pages 默认值: 2000→5000
sed -i 's/max_pages: int = 2000,/max_pages: int = 5000,/g' "$F"

# run_sync 中的默认值
sed -i 's/or 50,/or 500,/g' "$F"
sed -i 's/or 100,/or 500,/g' "$F"
sed -i 's/or 2000)/or 5000)/g' "$F"

# 冷却期跳过（jst_perf 在运行时注入，这里只确保 JstSyncCheckpoint 可引用）

# ── aggregate_bootstrap.py ──
echo "[2/4] aggregate_bootstrap.py ..."
F="$BOT_DIR/aggregate_bootstrap.py"

# 导入页级重试
sed -i 's/from jst_api import jst_api_call$/from jst_api import jst_api_call, jst_api_call_with_page_retry/' "$F"

# 替换 API 调用
sed -i 's/await jst_api_call(/await jst_api_call_with_page_retry(/g' "$F"

# 间隔
sed -i 's/INTER_PAGE_SLEEP = 0\.0[0-9]*/INTER_PAGE_SLEEP = 0.0/' "$F"
sed -i 's/INTER_SLICE_SLEEP = 0\.[0-9]*/INTER_SLICE_SLEEP = 0.01/' "$F"

# page_size
sed -i 's/"page_size": 100/"page_size": 500/g' "$F"
sed -i 's/"page_size": 50/"page_size": 500/g' "$F"

# max_pages_per_slice
sed -i 's/"max_pages_per_slice": 2000/"max_pages_per_slice": 5000/g' "$F"
sed -i 's/"max_pages_per_slice": 500/"max_pages_per_slice": 5000/g' "$F"

# 资源间间隔
sed -i 's/await asyncio\.sleep(2)/await asyncio.sleep(0.01)/g' "$F"

# ── app.py ──
echo "[3/4] app.py ..."
F="$BOT_DIR/app.py"

# 添加 import jst_perf（在第一行 import 之前）
if ! grep -q "import jst_perf" "$F"; then
    sed -i '1s/^# -\*- coding:utf-8 -\*-\n/# -*- coding:utf-8 -*-\nimport jst_perf  # 性能补丁，必须最先导入\n/' "$F"
    # 如果上面不匹配，尝试在 # -*- coding 后面插入
    if ! grep -q "import jst_perf" "$F"; then
        sed -i '/^# -\*- coding:utf-8 -\*-/a import jst_perf  # 性能补丁，必须最先导入' "$F"
    fi
fi

# Semaphore 12→20
sed -i 's/asyncio\.Semaphore(12)/asyncio.Semaphore(20)/' "$F"

# ── llm_service.py ──
echo "[4/4] llm_service.py ..."
F="$BOT_DIR/llm_service.py"

# 修复 _extract_time_range_args_from_text 缺少第二参数
sed -i 's/_extract_time_range_args_from_text(user_input)$/_extract_time_range_args_from_text(user_input, {})/' "$F"

echo "=== 补丁应用完成 ==="
