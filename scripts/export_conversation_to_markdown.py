import json
import os
import re

transcript_path = 'transcripts/transcript_full.jsonl'
out_dir = 'transcripts/chronology'
os.makedirs(out_dir, exist_ok=True)

print("Starting conversation export from transcript_full.jsonl...")

# Define volume split points based on step count or dates
volumes = [
    {
        "id": 1,
        "title": "Volume 1: Foundations, Exploration & Early SOTA (Week 3 to Hybrid v4)",
        "file": "Volume_1_Foundations_and_Hybrid_SOTA.md",
        "start_step": 0,
        "end_step": 4000
    },
    {
        "id": 2,
        "title": "Volume 2: Championship Iterations & Metric Scaling (v6 to v11.1)",
        "file": "Volume_2_Championship_v6_to_v11.md",
        "start_step": 4000,
        "end_step": 8000
    },
    {
        "id": 3,
        "title": "Volume 3: The AlphaMS Era, Rigorous Post-Mortems & 0.456 Benchmark",
        "file": "Volume_3_AlphaMS_Era_and_PostMortems.md",
        "start_step": 8000,
        "end_step": 12000
    },
    {
        "id": 4,
        "title": "Volume 4: The 0.462-0.464 Breakthrough, Sovereign Engineering & Beyond",
        "file": "Volume_4_Breakthrough_0464_and_Sovereign.md",
        "start_step": 12000,
        "end_step": 999999
    }
]

cur_vol_idx = 0
cur_vol = volumes[cur_vol_idx]
out_fp = open(os.path.join(out_dir, cur_vol["file"]), "w", encoding="utf-8")
out_fp.write(f"# {cur_vol['title']}\n\n")
out_fp.write("Comprehensive unedited conversation transcript generated from raw runtime telemetry.\n\n---\n\n")

full_fp = open("transcripts/FULL_CONVERSATION.md", "w", encoding="utf-8")
full_fp.write("# Enveda CASMI 2026: Complete Competition Dialogue & Experimentation Log\n\n")
full_fp.write("This file contains the complete chronological dialogue between the User and Antigravity throughout the Enveda CASMI 2026 competition.\n\n---\n\n")

step_count = 0
user_msgs = 0
agent_msgs = 0

with open(transcript_path, "r", encoding="utf-8") as f:
    for line in f:
        step_count += 1
        obj = json.loads(line)
        step_idx = obj.get("step_index", step_count)
        msg_type = obj.get("type", "")
        source = obj.get("source", "")
        created_at = obj.get("created_at", "")
        content = obj.get("content", "")
        thinking = obj.get("thinking", "")
        tool_calls = obj.get("tool_calls", [])

        # Check volume boundary
        if step_count > cur_vol["end_step"] and cur_vol_idx < len(volumes) - 1:
            out_fp.close()
            cur_vol_idx += 1
            cur_vol = volumes[cur_vol_idx]
            out_fp = open(os.path.join(out_dir, cur_vol["file"]), "w", encoding="utf-8")
            out_fp.write(f"# {cur_vol['title']}\n\n")
            out_fp.write("Comprehensive conversation transcript generated from raw runtime telemetry.\n\n---\n\n")

        # Format message
        entry_text = ""
        if msg_type == "USER_INPUT":
            user_msgs += 1
            entry_text += f"\n\n## 👤 USER (Step {step_idx} | {created_at})\n\n"
            # Strip system context tags if present in prompt
            clean_content = content
            if "<USER_REQUEST>" in clean_content:
                m = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", clean_content, re.DOTALL)
                if m:
                    clean_content = m.group(1).strip()
            entry_text += f"{clean_content}\n\n---\n"

        elif msg_type == "PLANNER_RESPONSE":
            agent_msgs += 1
            entry_text += f"\n\n### 🤖 ANTIGRAVITY (Step {step_idx} | {created_at})\n\n"
            if content:
                entry_text += f"{content.strip()}\n\n"
            if tool_calls:
                entry_text += "**Tool Invocations:**\n"
                for tc in tool_calls:
                    fn = tc.get("function", {}).get("name", "tool")
                    args = tc.get("function", {}).get("arguments", {})
                    summary = ""
                    if isinstance(args, dict):
                        summary = args.get("toolSummary", "") or args.get("CommandLine", "")[:60]
                    entry_text += f"- `{fn}`: {summary}\n"
                entry_text += "\n"
            entry_text += "---\n"

        elif msg_type == "GENERIC" and source == "USER_EXPLICIT":
            # Sometimes user inputs are marked GENERIC/USER_EXPLICIT
            if content and not content.startswith("[Task id") and not content.startswith("Created At"):
                user_msgs += 1
                entry_text += f"\n\n## 👤 USER (Step {step_idx} | {created_at})\n\n{content.strip()}\n\n---\n"

        if entry_text:
            out_fp.write(entry_text)
            full_fp.write(entry_text)

out_fp.close()
full_fp.close()

print(f"Export complete!")
print(f"Total steps processed: {step_count}")
print(f"User messages: {user_msgs}")
print(f"Antigravity responses: {agent_msgs}")
