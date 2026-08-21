from __future__ import annotations

import json
import sys


NO_MODEL_LIST = "--no-model-list" in sys.argv


def send(message):
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


for raw_line in sys.stdin:
    try:
        message = json.loads(raw_line)
    except json.JSONDecodeError:
        continue
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params", {})
    if request_id is None:
        continue
    if method == "initialize":
        send({"id": request_id, "result": {"serverInfo": {"name": "fake", "version": "1"}}})
    elif method == "model/list":
        if NO_MODEL_LIST:
            send({"id": request_id, "error": {"code": -32601, "message": method}})
            continue
        send(
            {
                "id": request_id,
                "result": {
                    "data": [
                        {
                            "id": "gpt-5.6-luna",
                            "model": "gpt-5.6-luna",
                            "displayName": "GPT-5.6 Luna",
                            "description": "fixture",
                            "hidden": False,
                            "isDefault": True,
                            "defaultReasoningEffort": "medium",
                            "supportedReasoningEfforts": [
                                {"reasoningEffort": "max", "description": "fixture"}
                            ],
                        }
                    ],
                    "nextCursor": None,
                },
            }
        )
    elif method == "account/read":
        send(
            {
                "id": request_id,
                "result": {
                    "account": {"type": "chatgpt", "email": "fixture@example.com", "planType": "pro"},
                    "requiresOpenaiAuth": True,
                },
            }
        )
    elif method == "account/rateLimits/read":
        send({"id": request_id, "result": {"rateLimits": {"primary": None}}})
    elif method == "thread/start":
        send({"id": request_id, "result": {"thread": {"id": "thread-fixture"}}})
    elif method == "turn/start":
        turn_id = "turn-fixture"
        send(
            {
                "id": request_id,
                "result": {"turn": {"id": turn_id, "items": [], "status": "inProgress"}},
            }
        )
        user_text = params.get("input", [{}])[0].get("text", "{}")
        payload = json.loads(user_text)
        artifact = payload.get("artifact")
        if artifact:
            lines = payload.get("lines", [])
            first = lines[0] if lines else {"filename": "scene.json", "index": 1, "text": "拓也先生"}
            evidence = [{
                "filename": first.get("filename", "scene.json"),
                "index": int(first.get("index", 1)),
                "text": first.get("text", ""),
            }]
            if artifact == "address":
                result_items = [{
                    "speaker": "凜",
                    "addressee": "拓也",
                    "allowed": ["拓也先生"],
                    "confidence": 0.91,
                    "reason": "fixture address",
                    "evidence": evidence,
                }]
            elif artifact == "pov":
                result_items = [{
                    "filename": first.get("filename", "scene.json"),
                    "pov": "凜",
                    "gender": "女",
                    "note": "fixture pov",
                    "confidence": 0.82,
                    "reason": "fixture pov",
                    "evidence": evidence,
                }]
            elif artifact == "route":
                result_items = [{
                    "route": "共通線",
                    "files": [first.get("filename", "scene.json")],
                    "summary": "凜與拓也相遇。",
                    "confidence": 0.88,
                    "reason": "fixture route",
                    "evidence": evidence,
                }]
            else:
                result_items = [{
                    "source": "拓也先生",
                    "target": "拓也老師",
                    "category": "gpt",
                    "note": "固定稱呼",
                    "confidence": 0.9,
                    "reason": "fixture dictionary",
                    "evidence": evidence,
                }]
            final_text = json.dumps({"items": result_items}, ensure_ascii=False)
            send(
                {
                    "method": "turn/completed",
                    "params": {
                        "threadId": "thread-fixture",
                        "turn": {
                            "id": turn_id,
                            "items": [{
                                "id": "message-fixture",
                                "type": "agentMessage",
                                "phase": "final_answer",
                                "text": final_text,
                            }],
                            "status": "completed",
                        },
                    },
                }
            )
            continue
        mode = payload.get("mode")
        result_items = []
        for item in payload.get("items", []):
            baseline = item.get("post_src", "") if mode == "preprocess" else item.get("current_translation", "")
            suffix = "、補足" if mode == "preprocess" else "（AI修正）"
            result_items.append(
                {
                    "selection_id": item["selection_id"],
                    "action": "replace",
                    "suggested_text": baseline + suffix,
                    "issue_codes": [item.get("problem", "") or "fixture"],
                    "reason": "fixture correction",
                }
            )
        final_text = json.dumps({"items": result_items}, ensure_ascii=False)
        send(
            {
                "method": "turn/completed",
                "params": {
                    "threadId": "thread-fixture",
                    "turn": {
                        "id": turn_id,
                        "items": [
                            {
                                "id": "message-fixture",
                                "type": "agentMessage",
                                "phase": "final_answer",
                                "text": final_text,
                            }
                        ],
                        "status": "completed",
                    },
                },
            }
        )
    elif method == "turn/interrupt":
        send({"id": request_id, "result": {}})
    else:
        send({"id": request_id, "error": {"code": -32601, "message": method}})
