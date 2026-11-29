"""Patch vibe swarm worker: plan-only turns get nudged into Phase 2 instead of failing the contract.

Re-apply after any vibe-trading-ai reinstall: python tools/patch_vibe_worker.py (idempotent)."""
import pathlib

p = pathlib.Path(r"C:/Users/gower/OneDrive/Documents/Gemini-TradingAgents/.tools/vibe/Lib/site-packages/src/swarm/worker.py")
t = p.read_text(encoding="utf-8")

old_init = """    data_tool_calls = 0
    content_filter_count = 0
    consecutive_content_filter_count = 0
    stream_failure_streak = 0
"""
new_init = """    data_tool_calls = 0
    content_filter_count = 0
    consecutive_content_filter_count = 0
    stream_failure_streak = 0
    phase2_nudges = 0
"""
assert t.count(old_init) == 1, "init block not unique (or already patched: init marker present)"
t = t.replace(old_init, new_init)

old_final = """        # If no tool calls, this is the final response
        if not response.has_tool_calls:
            summary = response.content or last_assistant_content or "(no summary)"
"""
new_final = """        # If no tool calls, this is the final response
        if not response.has_tool_calls:
            # Plan-only turn guard: some models (grok, glm) obey "Phase 1 - Plan
            # (0 tool calls)" literally and end the turn without executing.
            # Nudge them into Phase 2 instead of failing the deliverable contract.
            if (iteration + 1 < max_iterations and phase2_nudges < 2
                    and not data_tool_calls and not _report_written(artifact_dir)):
                phase2_nudges += 1
                _emit(event_callback, "worker_text", agent_id, task_id,
                      {"content": "(plan-only turn; nudging into Phase 2 execution)", "iteration": iteration})
                messages.append({
                    "role": "user",
                    "content": ("<system>Your plan is noted. Phase 2 starts NOW: execute it with tool calls in this turn. "
                                "End with a write_file call for report.md as required.</system>"),
                })
                continue
            summary = response.content or last_assistant_content or "(no summary)"
"""
assert t.count(old_final) == 1, "finalize block not unique"
t = t.replace(old_final, new_final)

# Prompt reword: the plan phase must not be a whole turn. Match both the em-dash and ascii forms.
n = 0
for dash in ("\u2014", "-"):
    old_p = f'"**Phase 1 {dash} Plan (0 tool calls):** Before calling any tool, state your plan in 3-5 bullet points.\\n\\n"'
    new_p = ('"**Phase 1 - Plan:** You may open with a 3-5 bullet plan, but do NOT stop there: continue in the SAME response '
             'with your Phase 2 tool calls. A response that contains only a plan fails the deliverable contract.\\n\\n"')
    c = t.count(old_p)
    n += c
    t = t.replace(old_p, new_p)
assert n >= 1, "prompt line not found in either dash form"
p.write_text(t, encoding="utf-8")
print(f"worker.py patched: init + nudge guard + {n} prompt line(s) reworded")
