# 飞书机器人\+本地Ollama\+聚水潭API 核心开发文档（给AI用）

# 一、核心功能与需求

## 1\.1 功能目标

开发飞书聊天机器人，实现：飞书用户发文本指令 → 本地Ollama豆包模型解析意图（仅输出api和biz参数） → 本地Python代码调用聚水潭API → 统一格式返回结果至飞书，全程零致幻、数据绝对安全。

## 1\.2 核心约束

- 安全：聚水潭密钥仅存本地代码，不传入模型、不发飞书、不泄露；

- 防幻觉：模型仅解析意图，不执行代码、不编造接口/参数，返回结果固定格式；

- 执行：仅本地Python代码调用聚水潭API、计算签名；Ollama离线运行，不联网。

# 二、完整实现代码（AI直接复用/参考）

```python
# -*- coding:utf-8 -*-
import json
import time
import hashlib
import requests
from flask import Flask, request, jsonify

# ===================== 配置参数（需替换实际飞书凭证） =====================
# 飞书机器人配置
FEISHU_APP_ID = ""
FEISHU_APP_SECRET = ""
FEISHU_VERIFY_TOKEN = ""
FEISHU_BOT_URL = "https://open.feishu.cn/open-apis/im/v1/messages"

# 聚水潭配置（固定不变）
JST_APP_KEY = 'your_app_key'          # 从聚水潭开放平台获取
JST_APP_SECRET = 'your_app_secret'    # 从聚水潭开放平台获取
JST_ACCESS_TOKEN = 'your_access_token'  # 从聚水潭开放平台获取
JST_HOST = 'https://openapi.jushuitan.com'
ALLOW_JST_API = ["/open/shops/query"]  # API白名单

# 本地Ollama配置
OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "doubao"

# Flask服务配置
app = Flask(__name__)

# ===================== 聚水潭API调用工具 =====================
def get_timestamp():
    return str(int(time.time()))

def get_sign(params):
    sorted_keys = sorted(params.keys())
    s = JST_APP_SECRET
    for k in sorted_keys:
        if k == "sign":
            continue
        s += k + str(params[k])
    return hashlib.md5(s.encode("utf-8")).hexdigest().lower()

def jst_api_call(api_url, biz_data):
    if api_url not in ALLOW_JST_API:
        return {"code":403,"msg":"暂无该接口权限","data":{}}
    biz_str = json.dumps(biz_data, ensure_ascii=False)
    params = {
        "app_key": JST_APP_KEY,
        "access_token": JST_ACCESS_TOKEN,
        "timestamp": get_timestamp(),
        "version": "2",
        "charset": "utf-8",
        "biz": biz_str
    }
    params["sign"] = get_sign(params)
    headers = {"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"}
    try:
        res = requests.post(JST_HOST+api_url, data=params, headers=headers, timeout=10)
        raw_data = res.json()
        # 统一固定返回格式
        return {
            "msg": raw.get("msg", ""),
            "code": raw.get("code", 999),
            "data": {
                "pages": "",
                "datas": raw.get("data", {}).get("shops", []),
                "count": "",
                "current_page": "",
                "page_size": ""
            },
            "request_id": ""
        }
    except Exception as e:
        return {"code":500,"msg":f"请求异常：{str(e)}","data":{}}

# ===================== Ollama模型意图解析 =====================
def parse_user_intent(user_text):
    sys_prompt = """仅解析用户需求，依据知识库，只输出纯JSON：{"api":"接口地址","biz":{参数}}，无匹配则返回{"api":"","biz":{}}，严禁编造、额外解释"""
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "messages": [
            {"role":"system","content":sys_prompt},
            {"role":"user","content":user_text}
        ]
    }
    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=20)
        return json.loads(resp.json()["message"]["content"].strip())
    except:
        return {"api":"","biz":{}}

# ===================== 飞书消息收发 =====================
@app.route('/feishu/event', methods=['GET','POST'])
def feishu_event():
    # 飞书验证
    if request.method == "GET":
        if request.args.get("verify_token") == FEISHU_VERIFY_TOKEN:
            return request.args.get("challenge")
        return "校验失败"
    # 接收并处理消息
    body = request.get_json()
    event = body.get("event", {})
    if event.get("msg_type") != "text":
        return jsonify({})
    user_text = event.get("content")
    open_id = event.get("sender", {}).get("sender_id", {}).get("open_id")
    
    # 解析意图→调用API→回复消息
    intent = parse_user_intent(user_text)
    result = jst_api_call(intent.get("api"), intent.get("biz", {}))
    send_feishu_msg(open_id, json.dumps(result, ensure_ascii=False, indent=2))
    return jsonify({})

def send_feishu_msg(open_id, text):
    # 获取飞书token并发送消息
    token_res = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": FEISHU_APP_ID, "app_secret": FEISHU_APP_SECRET}
    ).json()
    headers = {"Authorization":f"Bearer {token_res.get('tenant_access_token')}","Content-Type":"application/json"}
    requests.post(
        f"{FEISHU_BOT_URL}/send?receive_id_type=open_id",
        headers=headers,
        json={"receive_id": open_id, "content": json.dumps({"text":text}), "msg_type": "text"}
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=False)
```

# 三、关键说明

1\. 飞书APP\_ID、APP\_SECRET、VERIFY\_TOKEN需替换为自建应用实际凭证；

2\. 运行前需启动本地Ollama（已拉取doubao模型）和内网穿透（确保飞书能访问本地服务）；

3\. 代码已包含签名计算、接口白名单、格式统一，AI无需额外修改核心逻辑。

> （注：文档部分内容可能由 AI 生成）
