from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections import deque
from contextlib import suppress
from typing import Any

from GalTransl.AIAssist.config import (
    AIAssistConfigurationError,
    AIAssistProviderError,
)
from GalTransl.AIAssist.providers.base import AIAssistProvider


class _JsonLineRpcClient:
    def __init__(self, command: str, args: list[str]) -> None:
        self.command = command
        self.args = args
        self.process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self._stderr_task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self.notifications: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.stderr_lines: deque[str] = deque(maxlen=40)
        self._next_id = 1

    async def start(self) -> None:
        if self.process is not None:
            return
        try:
            self.process = await asyncio.create_subprocess_exec(
                self.command,
                *self.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise AIAssistProviderError(
                f"AI Assist app-server command not found: {self.command}"
            ) from exc
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._read_stderr())

    async def _read_stdout(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        try:
            while True:
                raw = await self.process.stdout.readline()
                if not raw:
                    break
                try:
                    message = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if not isinstance(message, dict):
                    continue
                message_id = message.get("id")
                if message_id is not None and ("result" in message or "error" in message):
                    future = self._pending.pop(message_id, None)
                    if future is not None and not future.done():
                        if "error" in message:
                            future.set_exception(
                                AIAssistProviderError(
                                    f"app-server request failed: {message['error']}"
                                )
                            )
                        else:
                            future.set_result(message.get("result"))
                    continue
                if message_id is not None and "method" in message:
                    # AI Assist never grants tool/permission requests. Returning a
                    # JSON-RPC error also lets non-Codex compatible servers fail fast.
                    await self._write(
                        {
                            "id": message_id,
                            "error": {
                                "code": -32601,
                                "message": "AI Assist does not accept server requests",
                            },
                        }
                    )
                    continue
                if "method" in message:
                    await self.notifications.put(message)
        finally:
            detail = "\n".join(self.stderr_lines)
            error = AIAssistProviderError(
                "app-server exited before completing the request"
                + (f": {detail}" if detail else "")
            )
            for future in list(self._pending.values()):
                if not future.done():
                    future.set_exception(error)
            self._pending.clear()

    async def _read_stderr(self) -> None:
        assert self.process is not None and self.process.stderr is not None
        while True:
            raw = await self.process.stderr.readline()
            if not raw:
                return
            self.stderr_lines.append(raw.decode("utf-8", errors="replace").strip())

    async def _write(self, message: dict[str, Any]) -> None:
        if self.process is None or self.process.stdin is None:
            raise AIAssistProviderError("app-server is not running")
        payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        self.process.stdin.write(payload.encode("utf-8") + b"\n")
        await self.process.stdin.drain()

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if self.process is None:
            await self.start()
        request_id = self._next_id
        self._next_id += 1
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        await self._write({"id": request_id, "method": method, "params": params or {}})
        return await future

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._write({"method": method, "params": params or {}})

    async def close(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.close()
            with suppress(Exception):
                await process.stdin.wait_closed()
        if process.returncode is None:
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=1)
        if process.returncode is None:
            process.terminate()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=2)
        if process.returncode is None:
            process.kill()
            await process.wait()
        for task in (self._reader_task, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(
            *[task for task in (self._reader_task, self._stderr_task) if task],
            return_exceptions=True,
        )


class AppServerProvider(AIAssistProvider):
    """JSONL/stdio App Server provider.

    ``command`` and ``args`` are configuration, so the adapter is not coupled to
    the Codex executable name. Any compatible App Server can replace it.
    """

    def __init__(self, config: dict[str, Any], options: dict[str, Any]) -> None:
        super().__init__(config, options)
        command = str(options.get("command", "")).strip()
        raw_args = options.get("args", [])
        transport = str(options.get("transport", "stdio")).strip().lower()
        if not command:
            raise AIAssistConfigurationError(
                "aiAssist.providerOptions.app-server.command is required"
            )
        if not isinstance(raw_args, list) or not all(isinstance(arg, str) for arg in raw_args):
            raise AIAssistConfigurationError(
                "aiAssist.providerOptions.app-server.args must be a string list"
            )
        if transport != "stdio":
            raise AIAssistConfigurationError(
                "the app-server provider currently supports transport: stdio"
            )
        self.client = _JsonLineRpcClient(command, list(raw_args))
        self.validate_model = bool(options.get("validateModel", True))
        self._models: list[dict[str, Any]] | None = None
        self._isolated_cwd: tempfile.TemporaryDirectory[str] | None = None
        self._started = False

    async def start(self) -> None:
        if self._started:
            return
        await self.client.start()
        await asyncio.wait_for(
            self.client.request(
                "initialize",
                {
                    "clientInfo": {
                        "name": "galtransl-ai-assist",
                        "title": "GalTransl AI Assist",
                        "version": "0.1.0",
                    }
                },
            ),
            timeout=min(self.timeout, 30),
        )
        await self.client.notify("initialized", {})
        self._started = True

    async def close(self) -> None:
        await self.client.close()
        if self._isolated_cwd is not None:
            self._isolated_cwd.cleanup()
            self._isolated_cwd = None
        self._started = False

    async def _model_catalog(self) -> list[dict[str, Any]]:
        if self._models is not None:
            return self._models
        result = await asyncio.wait_for(
            self.client.request("model/list", {"includeHidden": True}),
            timeout=min(self.timeout, 30),
        )
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            self._models = []
        else:
            self._models = [item for item in result["data"] if isinstance(item, dict)]
        return self._models

    async def _validate_requested_model(self) -> list[dict[str, Any]]:
        if not self.validate_model:
            return []
        models = await self._model_catalog()
        matches = [
            item for item in models
            if self.model in {str(item.get("id", "")), str(item.get("model", ""))}
        ]
        if self.validate_model and not matches:
            raise AIAssistProviderError(
                f"model {self.model!r} is not available from the configured app-server"
            )
        if matches:
            efforts = {
                str(option.get("reasoningEffort", ""))
                for option in matches[0].get("supportedReasoningEfforts", [])
                if isinstance(option, dict)
            }
            if efforts and self.effort not in efforts:
                raise AIAssistProviderError(
                    f"reasoning effort {self.effort!r} is not supported by {self.model}; "
                    f"available: {', '.join(sorted(efforts))}"
                )
        return models

    async def status(self) -> dict[str, Any]:
        await self.start()
        models: list[dict[str, Any]] = []
        if self.validate_model:
            models = await self._model_catalog()
        else:
            with suppress(Exception):
                models = await self._model_catalog()
        account: dict[str, Any] | None = None
        rate_limits: dict[str, Any] | None = None
        with suppress(Exception):
            value = await asyncio.wait_for(
                self.client.request("account/read", {"refreshToken": False}),
                timeout=min(self.timeout, 15),
            )
            account = value if isinstance(value, dict) else None
        with suppress(Exception):
            value = await asyncio.wait_for(
                self.client.request("account/rateLimits/read", {}),
                timeout=min(self.timeout, 15),
            )
            rate_limits = value if isinstance(value, dict) else None
        matches = [
            item for item in models
            if self.model in {str(item.get("id", "")), str(item.get("model", ""))}
        ]
        efforts = []
        if matches:
            efforts = [
                str(option.get("reasoningEffort", ""))
                for option in matches[0].get("supportedReasoningEfforts", [])
                if isinstance(option, dict)
            ]
        return {
            "provider": "app-server",
            "available": bool(matches) if self.validate_model else True,
            "model": self.model,
            "reasoningEffort": self.effort,
            "supportedReasoningEfforts": efforts,
            "account": account,
            "rateLimits": rate_limits,
        }

    @staticmethod
    def _final_message(turn: dict[str, Any]) -> str:
        items = turn.get("items", []) if isinstance(turn, dict) else []
        messages = [
            item for item in items
            if isinstance(item, dict) and item.get("type") == "agentMessage"
        ]
        final_messages = [item for item in messages if item.get("phase") == "final_answer"]
        selected = final_messages[-1] if final_messages else (messages[-1] if messages else None)
        if not selected or not isinstance(selected.get("text"), str):
            raise AIAssistProviderError("app-server completed without a final agent message")
        return selected["text"]

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        output_schema: dict[str, Any],
    ) -> dict[str, Any]:
        await self.start()
        await self._validate_requested_model()
        if self._isolated_cwd is None:
            self._isolated_cwd = tempfile.TemporaryDirectory(prefix="galtransl-ai-assist-")

        thread_result = await asyncio.wait_for(
            self.client.request(
                "thread/start",
                {
                    "model": self.model,
                    "ephemeral": True,
                    "approvalPolicy": "never",
                    "sandbox": "read-only",
                    "cwd": os.path.abspath(self._isolated_cwd.name),
                    "baseInstructions": system_prompt,
                    "developerInstructions": (
                        "Do not use tools or inspect files. Use only the JSON payload in the user message. "
                        "Return a final answer conforming exactly to the requested output schema."
                    ),
                },
            ),
            timeout=min(self.timeout, 30),
        )
        try:
            thread_id = str(thread_result["thread"]["id"])
        except (KeyError, TypeError) as exc:
            raise AIAssistProviderError("invalid thread/start response") from exc

        turn_result = await asyncio.wait_for(
            self.client.request(
                "turn/start",
                {
                    "threadId": thread_id,
                    "model": self.model,
                    "effort": self.effort,
                    "input": [{"type": "text", "text": user_prompt}],
                    "outputSchema": output_schema,
                    "approvalPolicy": "never",
                    "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
                },
            ),
            timeout=min(self.timeout, 30),
        )
        try:
            turn_id = str(turn_result["turn"]["id"])
        except (KeyError, TypeError) as exc:
            raise AIAssistProviderError("invalid turn/start response") from exc

        try:
            while True:
                notification = await asyncio.wait_for(
                    self.client.notifications.get(), timeout=self.timeout
                )
                if notification.get("method") != "turn/completed":
                    continue
                params = notification.get("params", {})
                if params.get("threadId") != thread_id:
                    continue
                turn = params.get("turn", {})
                if str(turn.get("id", "")) != turn_id:
                    continue
                if turn.get("status") != "completed":
                    raise AIAssistProviderError(
                        f"AI Assist turn ended with status {turn.get('status')}: {turn.get('error')}"
                    )
                raw_text = self._final_message(turn)
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise AIAssistProviderError("AI Assist output must be a JSON object")
                return parsed
        except asyncio.TimeoutError as exc:
            with suppress(Exception):
                await self.client.request(
                    "turn/interrupt", {"threadId": thread_id, "turnId": turn_id}
                )
            raise AIAssistProviderError(
                f"AI Assist request timed out after {self.timeout:g} seconds"
            ) from exc
        except json.JSONDecodeError as exc:
            raise AIAssistProviderError("AI Assist returned invalid JSON") from exc
