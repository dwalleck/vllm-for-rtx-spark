"""Collect raw ticket-10 product evidence from one already verified loopback server."""

import argparse
import base64
import hashlib
import http.client
import json
import math
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

CHAT = "/v1/chat/completions"
MATCHED_BASALT_CONTEXT = 4096  # Effective context in the pinned ticket-09 run.
MAX_SAFE_CONTEXT_TARGET = 8192
CHAT_SETTINGS = {"temperature": 0, "top_p": 1, "seed": 0,
                 "chat_template_kwargs": {"enable_thinking": False}}
TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_parcel",
        "description": "Look up the current pickup code for a parcel.",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"parcel_id": {"type": "string"}, "include_history": {"type": "boolean"}},
            "required": ["parcel_id", "include_history"],
            "additionalProperties": False,
        },
    },
}
TOOL_ARGS = {"parcel_id": "PX-417", "include_history": False}
PICKUP_CODE = "LIME-592"
RECALL_CODE = "MINT-7462"


def utc_now():
    return datetime.now(UTC).isoformat()


def reject_non_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"JSON number out of range: {token}")
    return value


def json_value(text, **kwargs):
    try:
        return json.loads(text, parse_constant=reject_non_json_constant, parse_float=finite_float, **kwargs)
    except (ValueError, RecursionError):
        return None


def store_raw_body(row, raw):
    try:
        row["raw_body"] = raw.decode("utf-8")
    except UnicodeDecodeError:
        row["raw_body_base64"] = base64.b64encode(raw).decode("ascii")
        row["raw_body"] = raw.decode("utf-8", errors="replace")


def obj(value):
    return value if isinstance(value, dict) else {}


def first_choice(body):
    choices = obj(body).get("choices")
    return obj(choices[0]) if isinstance(choices, list) and choices else {}


def message(role, content):
    return {"role": role, "content": content}


def read_stream(response, row):
    lines, data, events = [], [], []
    try:
        while line := response.readline():
            lines.append(line)
            line = line.decode("utf-8", errors="replace").rstrip("\r\n")
            if line == "":
                if not data:
                    continue
                event = "\n".join(data)
                data.clear()
                events.append(event)
                if event == "[DONE]":
                    break
            else:
                field, _, value = line.partition(":")
                if field == "data":
                    data.append(value.removeprefix(" "))
    finally:
        store_raw_body(row, b"".join(lines))
        row["body"] = [event if event == "[DONE]" else json_value(event) for event in events]
        row["stream_done"] = bool(events and events[-1] == "[DONE]")
        row["stream_incomplete_event"] = bool(data)


def summarize(row):
    body = row.get("body")
    if row.get("stream_done") is not None:
        chunks = [obj(event) for event in body if event != "[DONE]"]
        deltas = [obj(first_choice(chunk).get("delta")) for chunk in chunks]
        finishes = [first_choice(chunk)["finish_reason"] for chunk in chunks
                    if first_choice(chunk).get("finish_reason") is not None]
        usage_indices = [i for i, chunk in enumerate(chunks) if isinstance(chunk.get("usage"), dict)]
        row.update(
            content="".join(delta["content"] for delta in deltas if isinstance(delta.get("content"), str)),
            finish_reason=finishes[-1] if finishes else None,
            stream_finish_reasons=finishes,
            stream_assistant_role=any(delta.get("role") == "assistant" for delta in deltas),
            stream_content_deltas=sum(bool(delta.get("content")) for delta in deltas),
            stream_usage_event_indices=usage_indices,
            usage=chunks[usage_indices[-1]]["usage"] if usage_indices else None,
            stream_errors=[chunk["error"] for chunk in chunks if "error" in chunk],
            stream_invalid_events=sum(not chunk for chunk in chunks),
        )
    else:
        choice = first_choice(body)
        assistant = obj(choice.get("message"))
        row.update(content=assistant.get("content", choice.get("text")),
                   reasoning_content=assistant.get("reasoning_content"),
                   finish_reason=choice.get("finish_reason"), usage=obj(body).get("usage"))


def infrastructure_problem(row):
    if row.get("transport_error"):
        return row["transport_error"]
    status = row["http_status"]
    if status >= 500 or status in (401, 403, 408, 429):
        return f"HTTP {status}: server, access, or availability error"
    errors = [obj(row.get("body")).get("error"), *row.get("stream_errors", [])]
    for error in map(obj, errors):
        if error.get("code") == "model_not_found" or (
            status == 404 and "does not exist" in str(error.get("message", "")).lower()
        ):
            return "The requested model is not being served"
        if error.get("type") == "server_error":
            return "Server reported an internal error"
    return None


def normal_text(row):
    return (row["http_status"] == 200 and "raw_body_base64" not in row and isinstance(row["content"], str)
            and bool(row["content"].strip()) and row["finish_reason"] in ("stop", "length"))


def normal_chat(row):
    assistant = obj(first_choice(row.get("body")).get("message"))
    return normal_text(row) and assistant.get("role") == "assistant"


def check(condition, success, failure):
    return ("pass", success) if condition else ("negative", failure)


class Run:
    def __init__(self, args, fixture, fixture_sha256):
        self.args = args
        self.report = {
            "schema_version": 1,
            "engine": args.engine,
            "model": args.model,
            "base_url": f"http://127.0.0.1:{args.port}",
            "started_utc": utc_now(),
            "status": "running",
            "quality_fixture": fixture,
            "quality_fixture_sha256": fixture_sha256,
            "requests": [],
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.exists():
            raise FileExistsError(args.output)
        self.journal = args.output.with_suffix(".journal")
        self.journal.touch(exist_ok=False)

    def write_report(self, out):
        json.dump(self.report, out, indent=2, ensure_ascii=True, allow_nan=False)
        out.write("\n")

    def save(self):
        # Append just the changed row. Readers of live evidence must not prevent
        # the next write on Windows; the final JSON is created once, never renamed.
        with self.journal.open("a", encoding="utf-8", newline="\n") as out:
            json.dump(self.report["requests"][-1], out, ensure_ascii=True, allow_nan=False)
            out.write("\n")

    def chat(self, messages, max_tokens, **extra):
        return {"model": self.args.model, **CHAT_SETTINGS, "messages": messages,
                "max_tokens": max_tokens, "stream": False, **extra}

    def finish(self, row, outcome, detail):
        row.update(outcome=outcome, detail=detail)
        self.save()
        return row

    def unmeasured(self, probe, outcome, detail, **metadata):
        row = {"probe": probe, "attempted": False, **metadata}
        self.report["requests"].append(row)
        return self.finish(row, outcome, detail)

    def request(self, probe, route, payload=None, **metadata):
        method = "GET" if payload is None else "POST"
        row = {"probe": probe, "attempted": True, "method": method, "route": route,
               "request": payload, "outcome": "in_progress", "started_utc": utc_now(),
               "http_status": None, **metadata}
        self.report["requests"].append(row)
        self.save()
        conn = http.client.HTTPConnection("127.0.0.1", self.args.port,
                                          timeout=240 if method == "POST" else 10)
        headers = {"Accept": "text/event-stream" if obj(payload).get("stream") else "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, route, data, headers)
            with conn.getresponse() as response:
                row.update(http_status=response.status, headers=response.getheaders())
                mime = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if obj(payload).get("stream") and mime == "text/event-stream":
                    read_stream(response, row)
                else:
                    raw = b""
                    try:
                        raw = response.read()
                    except http.client.IncompleteRead as exc:
                        raw = exc.partial
                        raise
                    finally:
                        store_raw_body(row, raw)
                        row["body"] = json_value(row["raw_body"])
        except (OSError, http.client.HTTPException) as exc:
            row["transport_error"] = repr(exc)
        finally:
            conn.close()
            row["finished_utc"] = utc_now()
            summarize(row)
        return row

    def probe(self, name, route, classify, payload=None, **metadata):
        row = self.request(name, route, payload, **metadata)
        infra = infrastructure_problem(row)
        outcome, detail = ("infrastructure_error", infra) if infra else classify(row)
        return self.finish(row, outcome, detail)


def model_row(row, model):
    models = obj(row.get("body")).get("data")
    return next((entry for entry in models if obj(entry).get("id") == model), {}) if isinstance(models, list) else {}


def context_limit(run, health, models):
    match = model_row(models, run.args.model)
    if run.args.engine == "basalt":
        health_body = obj(health.get("body"))
        advertised = {"health_max_context": health_body.get("max_context") if health["outcome"] == "pass" else None,
                      "models_n_ctx": obj(match.get("meta")).get("n_ctx") if models["outcome"] == "pass" else None}
    else:
        advertised = {"models_max_model_len": match.get("max_model_len") if models["outcome"] == "pass" else None}
    positive = {value for value in advertised.values() if type(value) is int and value > 0}
    limit = next(iter(positive)) if len(positive) == 1 else None
    run.report["advertised_context"] = {"fields": advertised, "effective_tokens": limit}
    return limit


def quality_probe(row):
    return ("collected", "Raw answer for independent rubric review") if normal_chat(row) else (
        "negative", "No usable assistant answer with a normal finish reason")


def streaming_probe(run):
    expected = "Copper kettles whistle when the water boils."
    body = run.chat([message("user", f"Reply with only this sentence: {expected}")], 48,
                    stream=True, stream_options={"include_usage": True})

    def classify(row):
        protocol_ok = (row["http_status"] == 200 and row.get("stream_done") and "raw_body_base64" not in row
                       and not row["stream_invalid_events"] and not row["stream_errors"]
                       and row["stream_assistant_role"] and row["stream_content_deltas"] > 0
                       and row["stream_finish_reasons"] == ["stop"])
        row["stream_protocol_ok"] = bool(protocol_ok)
        row["stream_usage_included"] = isinstance(row["usage"], dict)
        row["stream_expected_text_match"] = isinstance(row["content"], str) and row["content"].strip() == expected
        if not protocol_ok:
            return "negative", "Missing, invalid, interrupted, or unsuccessfully terminated SSE chat response"
        return check(row["stream_usage_included"], "Assistant SSE deltas, stop, [DONE], and requested usage",
                     "Assistant SSE worked but stream_options.include_usage did not return usage")

    run.probe("chat_stream", CHAT, classify, body)


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate object keys")
    return result


def tool_probes(run):
    initial = message("user", "Use lookup_parcel to find the current pickup code for parcel PX-417. "
                      "Do not include history. After you get the result, reply with only the pickup code.")

    def classify_call(row):
        assistant = obj(first_choice(row["body"]).get("message"))
        calls = assistant.get("tool_calls")
        call = obj(calls[0]) if isinstance(calls, list) and len(calls) == 1 else {}
        function = obj(call.get("function"))
        args_text = function.get("arguments")
        args = json_value(args_text, object_pairs_hook=unique_object) if isinstance(args_text, str) else None
        row["parsed_tool_arguments"] = args
        valid_call = (row["http_status"] == 200 and "raw_body_base64" not in row
                      and assistant.get("role") == "assistant" and call.get("type") == "function"
                      and isinstance(call.get("id"), str) and bool(call["id"].strip())
                      and function.get("name") == TOOL["function"]["name"]
                      and args == TOOL_ARGS and args["include_history"] is False)
        row["valid_tool_call"] = valid_call
        return check(valid_call and row["finish_reason"] == "tool_calls",
                     "Exactly one schema-conformant function call with the requested arguments",
                     "Expected one assistant lookup_parcel call with exact typed arguments, ID, and tool_calls finish")

    row = run.probe("tool_call", CHAT, classify_call,
                    run.chat([initial], 128, tools=[TOOL], tool_choice="auto"))
    if not row.get("valid_tool_call"):
        run.unmeasured("tool_result", "blocked_by_dependency", "No valid returned call to answer; no call ID invented")
        return
    assistant = row["body"]["choices"][0]["message"]
    call = assistant["tool_calls"][0]
    # The only tool is a fixed lookup receipt. Never run generated code or execute a model-selected command.
    history = [initial, {"role": "assistant", "content": assistant.get("content"), "tool_calls": [call]},
               {"role": "tool", "tool_call_id": call["id"],
                "content": json.dumps({"pickup_code": PICKUP_CODE})}]

    def classify_result(row):
        assistant = obj(first_choice(row["body"]).get("message"))
        return check(normal_chat(row) and row["finish_reason"] == "stop"
                     and row["content"].strip() == PICKUP_CODE and not assistant.get("tool_calls"),
                     "Replied with the pickup code available only in the tool result",
                     "Did not return the exact pickup code from the tool result as an assistant answer")

    run.probe("tool_result", CHAT, classify_result,
              run.chat(history, 48, tools=[TOOL], tool_choice="none"))


def recall_probe(run):
    history = []
    echoed = False
    prompts = (
        ("context_setup", f"The inventory seal for tray Alder is {RECALL_CODE}. Remember it; reply only NOTED, without repeating the seal."),
        ("context_distractor_weekend", "Unrelated task: list the days of the weekend, without explanation."),
        ("context_distractor_other_seal", "For a different tray called Birch, its seal is CLAY-3287. Reply only ACK, without repeating either seal."),
    )
    for name, text in prompts:
        history.append(message("user", text))
        row = run.probe(name, CHAT, lambda response: check(normal_chat(response), "Assistant turn collected",
                         "No usable assistant turn for the conversation"), run.chat(history.copy(), 48))
        if row["outcome"] != "pass":
            run.unmeasured("context_recall", "blocked_by_dependency", f"Missing real assistant turn for {name}")
            return
        echoed |= RECALL_CODE.lower() in row["content"].lower()
        history.append(message("assistant", row["content"]))
    history.append(message("user", "What is the inventory seal for tray Alder? Reply with the exact seal only."))

    def classify(row):
        if not normal_chat(row) or row["content"].strip() != RECALL_CODE:
            return "negative", "Did not reproduce the original seal after two distractor turns"
        if echoed:
            return "inconclusive", "Correct seal, but an earlier assistant turn re-exposed it"
        return "pass", "Correct seal recalled from the original user turn, not repeated by the assistant"

    run.probe("context_recall", CHAT, classify, run.chat(history, 48), earlier_assistant_echo=echoed)


def overflow_probe(run, advertised_limit):
    is_basalt = run.args.engine == "basalt"
    target = advertised_limit if is_basalt else MATCHED_BASALT_CONTEXT
    if target is None or target > MAX_SAFE_CONTEXT_TARGET:
        run.unmeasured("context_overflow", "inconclusive", "Basalt's effective limit is unknown or above the safe probe target",
                       target_context_tokens=target)
        return
    repetitions = (target + 128 + 9) // 10
    padding = " red orange yellow green blue violet brown black white gray" * repetitions
    prompt = "Padding follows; do not repeat it." + padding + "\nReply with only OK."
    cap = 16

    def classify(row):
        error = obj(row.get("body")).get("error")
        error_text = str(error).lower()
        reported_count = re.search(r"prompt \((\d+) tokens\)", error_text)
        used = obj(row["usage"]).get("prompt_tokens")
        row["measured_prompt_tokens"] = int(reported_count[1]) if reported_count else used
        if row["http_status"] == 400 and any(phrase in error_text for phrase in (
            "context window", "context length", "context_length_exceeded", "max_model_len"
        )):
            row["observed_behavior"] = "context_rejection"
            return "pass", "Explicit context rejection for the bounded payload"
        if normal_chat(row):
            row["observed_behavior"] = "accepted"
            if is_basalt:
                if type(used) is int and used + cap > target:
                    return "negative", "Advertised limit exceeded, but request was accepted"
                return "inconclusive", "No rejection and accepted usage does not establish that the prompt exceeded the limit"
            return "pass", "The vLLM reference accepted the Basalt-sized payload; vLLM's own limit was not probed"
        return "negative", "Neither an explicit context rejection nor a normal completion"

    run.probe("context_overflow", CHAT, classify, run.chat([message("user", prompt)], cap),
              target_context_tokens=target, matched_basalt_context_tokens=MATCHED_BASALT_CONTEXT,
              matches_preregistered_payload=target == MATCHED_BASALT_CONTEXT,
              prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(), padding_words=repetitions * 10,
              own_limit_probed=is_basalt)


def collect(run):
    engine, model = run.args.engine, run.args.model
    health = run.probe("health", "/health", lambda row: check(
        row["http_status"] == 200 and (engine != "basalt" or (
            obj(row["body"]).get("loaded") is True and obj(row["body"]).get("model") == model)),
        "Verified HTTP health", "Health did not identify a ready server for the requested model"))
    models = run.probe("models", "/v1/models", lambda row: check(
        row["http_status"] == 200 and bool(model_row(row, model)),
        "The served model is listed", "The served model is absent or the route did not return a model list"))
    limit = context_limit(run, health, models)
    run.probe("text_completion", "/v1/completions", lambda row: check(
        normal_text(row), "Legacy text-completion route returned a nonempty completion",
        "Legacy text-completion route did not return a normal completion"),
        {"model": model, "prompt": "Count: one, two,", "max_tokens": 12, "temperature": 0, "top_p": 1, "seed": 0})
    fixture = run.report["quality_fixture"]
    for item in fixture["prompts"]:
        payload = {"model": model, **fixture["settings"], "messages": [message("user", item["prompt"])]}
        if "response_format" in item:
            payload["response_format"] = item["response_format"]
        run.probe(item["id"], CHAT, quality_probe, payload, category=item["category"])
    streaming_probe(run)
    tool_probes(run)
    recall_probe(run)
    overflow_probe(run, limit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", required=True, type=Path, help="New JSON evidence file")
    parser.add_argument("--engine", required=True, choices=("basalt", "vllm"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not args.model.strip():
        parser.error("Provide a valid port and a nonempty served model ID")
    fixture_bytes = Path(__file__).with_name("quality.json").read_bytes()
    run = Run(args, json.loads(fixture_bytes), hashlib.sha256(fixture_bytes).hexdigest())
    completed = False
    try:
        collect(run)
        completed = True
    finally:
        outcomes = dict(Counter(row.get("outcome", "interrupted") for row in run.report["requests"]))
        run.report.update(status="complete" if completed else "interrupted", finished_utc=utc_now(), outcomes=outcomes)
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            run.write_report(out)
    print(json.dumps({"output": str(args.output), "outcomes": outcomes}))
    return 2 if outcomes.get("infrastructure_error") else 0


if __name__ == "__main__":
    raise SystemExit(main())
