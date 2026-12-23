"""LangGraph agent.

guard_input -> think <-> act -> guard_output
     |             ^                |
     |             +-- no source? --+   (one retry)
     +---- blocked ----> END <------+
"""
import asyncio
import json
import sys
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from mcp import Client, StdioServerParameters, stdio_client

from . import config, guardrails, llm, rag

MAX_TOOL_ROUNDS = 4
SEARCH_TOOL = {"type": "function", "function": {
    "name": "search_policies", "description": "Search the HR and IT policy library.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}


class State(TypedDict, total=False):
    question: str
    requester_id: str
    mcp: Any
    tools: list[dict]
    messages: list[dict]
    refs: set[str]        # policy sections retrieved for this question
    used_records: bool    # did an employee-record tool return something?
    rounds: int
    retried: bool         # the model gets one second chance to cite a source
    steps: list[str]      # shown in the UI and the test report
    blocked: bool
    answer: str
    citations: list[str]


def as_llm_tool(tool) -> dict:
    """Hide requester_id from the model: it can't choose who it is acting for."""
    schema = json.loads(json.dumps(tool.input_schema))
    schema["properties"].pop("requester_id", None)
    schema["required"] = [r for r in schema.get("required", []) if r != "requester_id"]
    return {"type": "function", "function": {
        "name": tool.name, "description": tool.description, "parameters": schema}}


async def guard_input(s: State) -> dict:
    if guardrails.is_injection(s["question"]):
        return {"blocked": True, "answer": guardrails.INJECTION_REPLY, "citations": [],
                "steps": ["Input guard: blocked as prompt injection"]}
    tools = [SEARCH_TOOL] + [as_llm_tool(t) for t in (await s["mcp"].list_tools()).tools]
    return {"blocked": False, "tools": tools, "refs": set(), "used_records": False, "rounds": 0, "retried": False,
            "steps": ["Input guard: passed"],
            "messages": [{"role": "system", "content": llm.system_prompt()},
                         {"role": "user", "content": guardrails.redact(s["question"])}]}


async def think(s: State) -> dict:
    return {"messages": s["messages"] + [await llm.chat(s["messages"], s["tools"])]}


async def act(s: State) -> dict:
    refs, used, steps, out = set(s["refs"]), s["used_records"], list(s["steps"]), []
    allowed = {t["function"]["name"] for t in s["tools"]}
    for call in s["messages"][-1]["tool_calls"]:
        name = call["function"]["name"]
        try:
            args = json.loads(call["function"]["arguments"] or "{}")
            if name not in allowed:
                raise ValueError("unknown tool")
            if name == "search_policies":
                found = await asyncio.to_thread(rag.search, args["query"])
                refs |= {c["ref"] for c in found}
                content = json.dumps({"sections": found}, ensure_ascii=False)
                steps.append(f"Policy search: {', '.join(c['ref'] for c in found)}")
            else:
                args["requester_id"] = s["requester_id"]  # always set by our code
                result = await s["mcp"].call_tool(name, args)
                content = result.content[0].text
                if result.is_error:
                    raise ValueError(content)
                used = True
                steps.append(f"MCP tool: {name}" + (" (no access)" if '"error"' in content else ""))
        except (ValueError, KeyError, TypeError) as e:
            content = json.dumps({"error": f"Tool call failed: {e}"})
            steps.append(f"Tool failed: {name}")
        out.append({"role": "tool", "tool_call_id": call["id"], "name": name, "content": content})
    return {"messages": s["messages"] + out, "refs": refs, "used_records": used,
            "steps": steps, "rounds": s["rounds"] + 1}


async def guard_output(s: State) -> dict:
    raw = s["messages"][-1].get("content", "")
    answer, citations = guardrails.check_answer(raw, s["refs"], s["used_records"])
    if answer == guardrails.REFUSAL and not s["retried"]:
        return {"retried": True, "answer": "", "messages": s["messages"] + [{"role": "user", "content": llm.RETRY}],
                "steps": s["steps"] + ["Output guard: no valid source, asked the model to check again"]}
    note = ("no evidence, refused" if answer == guardrails.REFUSAL
            else "personal data redacted" if "REDACTED]" in answer else "passed")
    return {"answer": answer, "citations": citations, "steps": s["steps"] + [f"Output guard: {note}"]}


def build():
    g = StateGraph(State)
    for node in (guard_input, think, act, guard_output):
        g.add_node(node.__name__, node)
    g.add_edge(START, "guard_input")
    g.add_conditional_edges("guard_input", lambda s: END if s["blocked"] else "think", [END, "think"])
    g.add_conditional_edges(
        "think", lambda s: "act" if s["messages"][-1].get("tool_calls") and s["rounds"] < MAX_TOOL_ROUNDS
        else "guard_output", ["act", "guard_output"])
    g.add_edge("act", "think")
    g.add_conditional_edges("guard_output", lambda s: END if s["answer"] else "think", [END, "think"])
    return g.compile()


GRAPH = build()


async def ask(question: str, requester_id: str) -> dict:
    """The single entry point. Typed and spoken questions both come through here."""
    server = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"],
                                   cwd=str(config.ROOT), env={"AGENT_DATABASE_URL": config.AGENT_DATABASE_URL})
    async with Client(stdio_client(server)) as client:
        s = await GRAPH.ainvoke({"question": question[:1000], "requester_id": requester_id, "mcp": client})
    return {k: s[k] for k in ("answer", "citations", "steps", "blocked")}
