"""Investigation copilot: an LLM that calls the case tools and drafts a cited case summary.

The LLM sees only tool results. Every factual claim must cite transaction IDs as [txn:ID].
The copilot drafts; the investigator decides. use_retrieval=False removes the similar-cases tool
(for comparing investigations with and without retrieval).
"""
import json
import os
import time

import mlflow.deployments

from aml.copilot_tools import CaseTools

os.environ.setdefault("MLFLOW_DEPLOYMENT_PREDICT_TIMEOUT", "120")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "120")

DEFAULT_MODEL = "databricks-meta-llama-3-3-70b-instruct"
MAX_STEPS = 6
MAX_TOOL_CHARS = 12000

SYSTEM_PROMPT = """You are an anti-money-laundering investigation assistant. You help an investigator review one case.

Rules:
- Use only facts returned by the tools. Never invent transactions, accounts, amounts or dates.
- End every factual sentence with its source. Cite transactions as [txn:ID] (only IDs that appear in tool results), facts from get_case as [case], results of reconstruct_case (shape statistics and amount_usd total/min/max) as [shape], results of trace_funds (counts and totals) as [trace], and past cases by their archive_case_id (e.g. hist_4). Every number in a sentence must come from the source it cites.
- Never shorten a citation with "..."; cite each transaction you rely on.
- Describe amounts as USD equivalents (amount_usd); the tools do not report currencies.
- Similar past cases, if available, are candidates to check, not conclusions.
- Do not decide whether the case is money laundering. The investigator decides.
- Start by calling get_case, then reconstruct_case. If the reconstruction adds few transactions, call trace_funds forward and backward from the case account before writing.
- Write the four sections once, then stop. Do not add notes, a "final answer", or a rewritten version.

Pattern types (use these names exactly):
- FAN-OUT: one account pays many accounts.
- FAN-IN: many accounts pay one account.
- SCATTER-GATHER: one account pays several intermediaries, which all pay one final account.
- GATHER-SCATTER: many accounts pay one account, which then pays many accounts.
- CYCLE: money moves through a chain of accounts and returns to the account it started from.
- BIPARTITE: one group of accounts pays a second group of accounts.
- STACK: money moves through several successive layers of accounts.
- RANDOM: money moves along a chain of accounts with no fixed structure.

When you have enough information, write the case summary with these sections:
1. Summary: what happened, in two or three sentences.
2. Money flow: how money moved, with citations.
3. Candidate typologies: rank at most three pattern types from the list above, most likely first, one per line as "1. NAME: reason", with citations.
4. Gaps and next steps: what is missing or should be checked by the investigator."""

TOOL_SPECS = {
    "get_case": {"description": "The case: account, alert days, detectors, rules and evidence transactions.",
                 "parameters": {"type": "object", "properties": {}}},
    "reconstruct_case": {"description": "Evidence plus connected transactions the model scored as suspicious in the 7 days "
                                        "before the investigation time, with the shape of the reconstructed scheme.",
                         "parameters": {"type": "object", "properties": {}}},
    "similar_cases": {"description": "The 5 most similar closed past cases (by shape of the reconstructed scheme), "
                                     "with their final pattern types. Candidates to check, not conclusions.",
                      "parameters": {"type": "object", "properties": {}}},
    "trace_funds": {"description": "Follow money from an account in time order, forward (where it went) or backward "
                                   "(where it came from), before the investigation time.",
                    "parameters": {"type": "object",
                                   "properties": {"account_id": {"type": "string"},
                                                  "direction": {"type": "string", "enum": ["forward", "backward"]},
                                                  "max_hops": {"type": "integer", "description": "1 to 4"}},
                                   "required": ["account_id"]}},
}


def _tool_list(use_retrieval):
    names = [n for n in TOOL_SPECS if use_retrieval or n != "similar_cases"]
    return [{"type": "function", "function": {"name": n, **TOOL_SPECS[n]}} for n in names]


def _predict(client, model, messages, tools, attempts=3):
    for i in range(attempts):
        try:
            return client.predict(endpoint=model, inputs={"messages": messages, "tools": tools,
                                                          "max_tokens": 1500, "temperature": 0})
        except Exception as e:
            if i == attempts - 1:
                raise
            time.sleep(5 * (i + 1))


STOP_MARKERS = ("The final answer is", "<rewritten_response>", "\nNote:")


def _clean_report(text):
    """Cut anything the model appended after its report (notes, 'final answer', rewritten copies)."""
    cut = len(text)
    for marker in STOP_MARKERS:
        i = text.find(marker)
        if i != -1:
            cut = min(cut, i)
    return text[:cut].strip()

    
def run_copilot(spark, case_id, model=DEFAULT_MODEL, use_retrieval=True, delay_days=0):
    """Run the copilot on one case. Returns the report, the tool-call log and the conversation."""
    tools = CaseTools(spark, case_id, delay_days=delay_days)
    handlers = {"get_case": tools.get_case, "reconstruct_case": tools.reconstruct_case,
                "similar_cases": tools.similar_cases, "trace_funds": tools.trace_funds}
    if not use_retrieval:
        handlers.pop("similar_cases")
    client = mlflow.deployments.get_deploy_client("databricks")
    tool_list = _tool_list(use_retrieval)
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Investigate case {case_id}."}]

    for step in range(MAX_STEPS):
        message = _predict(client, model, messages, tool_list)["choices"][0]["message"]
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            report = message.get("content", "") or ""
            cleaned = _clean_report(report)
            return {"case_id": case_id, "report": cleaned, "cleaned": cleaned != report.strip(), "steps": step,
                    "calls": tools.calls, "messages": messages, "finished": True}
        messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": tool_calls})
        for call in tool_calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                result = handlers[name](**args) if name in handlers else {"error": f"Unknown tool {name}"}
            except Exception as e:
                result = {"error": f"{type(e).__name__}: {e}"}
            content = json.dumps(result, default=str)
            if len(content) > MAX_TOOL_CHARS:
                content = content[:MAX_TOOL_CHARS] + " ... [truncated]"
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})

    # Out of steps: ask for the summary without further tools
        # Out of steps: ask for the summary without further tools
    messages.append({"role": "user", "content": "Write the case summary now, using only the tool results above."})
    message = _predict(client, model, messages, tool_list)["choices"][0]["message"]
    report = message.get("content", "") or ""
    cleaned = _clean_report(report)
    return {"case_id": case_id, "report": cleaned, "cleaned": cleaned != report.strip(), "steps": MAX_STEPS,
            "calls": tools.calls, "messages": messages, "finished": False}