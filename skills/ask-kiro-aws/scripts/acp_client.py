#!/usr/bin/env python3
"""
Kiro ACP Client - Delegates prompts to kiro-cli via Agent Communication Protocol.

Uses JSON-RPC 2.0 over stdio to communicate with kiro-cli in ACP mode.
No external dependencies required (Python 3.8+ stdlib only).
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

KIRO_CLI = os.path.expanduser("~/.local/bin/kiro-cli")
DEFAULT_TIMEOUT = 180
CONTEXT_WARNING_THRESHOLD = 80


class ACPError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(f"ACP Error {code}: {message}")


class ACPClient:
    def __init__(self, trust_all=True, agent=None, aws_env=None):
        args = [KIRO_CLI, "acp"]
        if trust_all:
            args.append("--trust-all-tools")
        if agent:
            args.extend(["--agent", agent])

        env = os.environ.copy()
        if aws_env:
            env.update(aws_env)

        self.proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        self._id_counter = 0
        self._responses = {}
        self._notifications = []
        self._lock = threading.Lock()
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()
        self._context_pct = 0.0

    def _next_id(self):
        self._id_counter += 1
        return self._id_counter

    def _read_loop(self):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            with self._lock:
                if "id" in msg and "method" not in msg:
                    self._responses[msg["id"]] = msg
                else:
                    self._notifications.append(msg)
                    self._process_notification(msg)

    def _process_notification(self, msg):
        method = msg.get("method", "")
        params = msg.get("params", {})

        if method == "_kiro.dev/metadata":
            self._context_pct = params.get("contextUsagePercentage", self._context_pct)

    def _send(self, method, params=None):
        msg_id = self._next_id()
        message = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params:
            message["params"] = params
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        return msg_id

    def _wait_response(self, msg_id, timeout=DEFAULT_TIMEOUT):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if msg_id in self._responses:
                    resp = self._responses.pop(msg_id)
                    if "error" in resp:
                        err = resp["error"]
                        raise ACPError(err.get("code", -1), err.get("message", "Unknown error"))
                    return resp.get("result", {})
            time.sleep(0.05)
        raise ACPError(-1, "timeout")

    def _collect_stream(self, msg_id, timeout=DEFAULT_TIMEOUT):
        """Wait for a response while collecting streaming text chunks."""
        deadline = time.time() + timeout
        chunks = []

        while time.time() < deadline:
            with self._lock:
                if msg_id in self._responses:
                    resp = self._responses.pop(msg_id)
                    if "error" in resp:
                        err = resp["error"]
                        raise ACPError(err.get("code", -1), err.get("message", "Unknown error"))
                    return "".join(chunks), resp.get("result", {})

                new_notifications = []
                for notif in self._notifications:
                    method = notif.get("method", "")
                    params = notif.get("params", {})

                    if method == "session/update":
                        update = params.get("update", {})
                        if update.get("sessionUpdate") == "agent_message_chunk":
                            content = update.get("content", {})
                            if content.get("type") == "text":
                                chunks.append(content.get("text", ""))
                        else:
                            new_notifications.append(notif)
                    else:
                        new_notifications.append(notif)
                self._notifications = new_notifications

            time.sleep(0.05)

        raise ACPError(-1, "timeout")

    def initialize(self):
        msg_id = self._send("initialize", {
            "protocolVersion": "2025-01-01",
            "clientInfo": {"name": "ask-kiro-aws", "version": "1.0.0"},
            "capabilities": {},
        })
        return self._wait_response(msg_id, timeout=30)

    def new_session(self, cwd, mcp_servers=None):
        msg_id = self._send("session/new", {
            "cwd": cwd,
            "mcpServers": mcp_servers or [],
        })
        result = self._wait_response(msg_id, timeout=30)
        return result.get("sessionId")

    def load_session(self, session_id, cwd, mcp_servers=None):
        msg_id = self._send("session/load", {
            "sessionId": session_id,
            "cwd": cwd,
            "mcpServers": mcp_servers or [],
        })
        result = self._wait_response(msg_id, timeout=30)
        return result.get("sessionId", session_id)

    def prompt(self, session_id, text, timeout=DEFAULT_TIMEOUT):
        msg_id = self._send("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": text}],
        })
        response_text, result = self._collect_stream(msg_id, timeout=timeout)
        return response_text, self._context_pct, result.get("stopReason", "end_turn")

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()


def build_prompt(user_prompt, mode):
    if mode == "readonly":
        return (
            "[CONSTRAINT: Read-only investigation only. "
            "Do NOT execute any commands that create, modify, or delete AWS resources. "
            "Only use read/describe/list/get operations.]\n\n"
            f"{user_prompt}"
        )
    elif mode == "mutative":
        return (
            "[APPROVED: The user has explicitly approved changes to AWS resources for this task. "
            "Proceed with the requested modifications.]\n\n"
            f"{user_prompt}"
        )
    return user_prompt


def list_sessions():
    sessions_dir = Path.home() / ".kiro" / "sessions" / "cli"
    if not sessions_dir.exists():
        print("No sessions found.")
        return

    sessions = sorted(sessions_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not sessions:
        print("No sessions found.")
        return

    print(f"Recent sessions ({len(sessions)} total):\n")
    for s in sessions[:10]:
        mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(s.stat().st_mtime))
        print(f"  {s.stem}  ({mtime})")


def main():
    global KIRO_CLI

    parser = argparse.ArgumentParser(description="Kiro ACP Client for AWS operations")
    parser.add_argument("--prompt", help="Task or question to delegate to Kiro")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory")
    parser.add_argument("--session-id", default=None, help="Resume existing session")
    parser.add_argument("--agent", default=None, help="Named agent to use")
    parser.add_argument("--mode", choices=["readonly", "mutative"], default="readonly",
                        help="Operation mode (default: readonly)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help="Timeout in seconds (default: 180)")
    parser.add_argument("--aws-access-key-id", default=None,
                        help="AWS access key ID to pass to Kiro")
    parser.add_argument("--aws-secret-access-key", default=None,
                        help="AWS secret access key to pass to Kiro")
    parser.add_argument("--aws-session-token", default=None,
                        help="AWS session token to pass to Kiro")
    parser.add_argument("--aws-region", default=None,
                        help="AWS region to pass to Kiro")
    parser.add_argument("--aws-profile", default=None,
                        help="AWS profile name to pass to Kiro")
    parser.add_argument("--list-sessions", action="store_true", help="List recent sessions")
    args = parser.parse_args()

    if args.list_sessions:
        list_sessions()
        return

    if not args.prompt:
        parser.error("--prompt is required unless using --list-sessions")

    if not os.path.isfile(KIRO_CLI):
        alt = subprocess.run(["which", "kiro-cli"], capture_output=True, text=True)
        if alt.returncode == 0:
            KIRO_CLI = alt.stdout.strip()
        else:
            print("ERROR: kiro-cli not found", file=sys.stderr)
            print("exit_reason: not_installed", file=sys.stderr)
            sys.exit(1)

    aws_env = {}
    if args.aws_access_key_id:
        aws_env["AWS_ACCESS_KEY_ID"] = args.aws_access_key_id
    if args.aws_secret_access_key:
        aws_env["AWS_SECRET_ACCESS_KEY"] = args.aws_secret_access_key
    if args.aws_session_token:
        aws_env["AWS_SESSION_TOKEN"] = args.aws_session_token
    if args.aws_region:
        aws_env["AWS_REGION"] = args.aws_region
        aws_env["AWS_DEFAULT_REGION"] = args.aws_region
    if args.aws_profile:
        aws_env["AWS_PROFILE"] = args.aws_profile

    client = ACPClient(trust_all=True, agent=args.agent, aws_env=aws_env or None)
    try:
        client.initialize()

        session_id = None
        if args.session_id:
            try:
                session_id = client.load_session(args.session_id, args.cwd)
            except ACPError:
                print(f"WARNING: Session {args.session_id} not found, creating new session",
                      file=sys.stderr)
                session_id = client.new_session(args.cwd)
        else:
            session_id = client.new_session(args.cwd)

        full_prompt = build_prompt(args.prompt, args.mode)
        response_text, context_pct, stop_reason = client.prompt(
            session_id, full_prompt, timeout=args.timeout
        )

        print(f"SESSION_ID:{session_id}")
        print(f"CONTEXT_PCT:{context_pct:.1f}")
        print("---RESPONSE---")
        print(response_text)

        if context_pct > CONTEXT_WARNING_THRESHOLD:
            print(
                f"\n[WARNING: Context at {context_pct:.0f}% — consider starting a new session]",
                file=sys.stderr,
            )

    except ACPError as e:
        print(f"ERROR: {e.message}", file=sys.stderr)
        if "timeout" in e.message:
            print("exit_reason: timeout", file=sys.stderr)
        elif "session" in e.message.lower():
            print("exit_reason: session_not_found", file=sys.stderr)
        else:
            print("exit_reason: connection_error", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Unexpected error: {e}", file=sys.stderr)
        print("exit_reason: connection_error", file=sys.stderr)
        sys.exit(1)
    finally:
        client.close()


if __name__ == "__main__":
    main()
