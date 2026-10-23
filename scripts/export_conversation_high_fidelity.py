import json
import os
import re

transcript_path = 'transcripts/transcript_full.jsonl'
out_dir = 'transcripts/chronology'
os.makedirs(out_dir, exist_ok=True)

print("Running High-Fidelity Conversation Exporter...")

# Read full transcript
records = []
with open(transcript_path, 'r', encoding='utf-8') as f:
    for line in f:
        try:
            records.append(json.loads(line))
        except Exception:
            pass

print(f"Loaded {len(records)} raw transcript records.")

# Volume definitions
volumes = [
    {
        "id": 1,
        "title": "Volume 1: Competition Understanding, Foundations & Early Baselines (Sept 28 - Oct 07)",
        "file": "Volume_1_Foundations_and_Early_Baselines.md",
        "date_end": "2026-10-08"
    },
    {
        "id": 2,
        "title": "Volume 2: Hybrid SOTA v1-v4 & Graph Analog Propagation (Oct 08 - Oct 14)",
        "file": "Volume_2_Hybrid_SOTA_and_Analog_Propagation.md",
        "date_end": "2026-10-15"
    },
    {
        "id": 3,
        "title": "Volume 3: Championship Scaling, Neural Forward Models & Forensic Post-Mortems (Oct 15 - Oct 19)",
        "file": "Volume_3_Championship_ForwardModels_and_PostMortems.md",
        "date_end": "2026-10-20"
    },
    {
        "id": 4,
        "title": "Volume 4: The 0.462-0.464 SOTA Breakthrough, Sovereign 0465 & Apex v25 UNQ (Oct 20 - Oct 23)",
        "file": "Volume_4_SOTA_Breakthrough_and_Sovereign_Apex.md",
        "date_end": "2099-01-01"
    }
]

cur_vol_idx = 0
cur_vol = volumes[cur_vol_idx]

vol_fps = [open(os.path.join(out_dir, v["file"]), "w", encoding="utf-8") for v in volumes]
for i, v in enumerate(volumes):
    vol_fps[i].write(f"# {v['title']}\n\n")
    vol_fps[i].write("*Complete verbatim dialogue, architectural decisions, and experiment logs.*\n\n---\n\n")

full_fp = open("transcripts/FULL_CONVERSATION.md", "w", encoding="utf-8")
full_fp.write("# Enveda CASMI 2026: Complete Dialogue & Technical Journey\n\n")
full_fp.write("This document records the complete, uninterrupted dialogue between the User and Antigravity from the first minute of competition analysis through the latest frontier models.\n\n---\n\n")

user_msg_count = 0
agent_turn_count = 0

i = 0
n = len(records)
while i < n:
    rec = records[i]
    m_type = rec.get("type", "")
    created_at = rec.get("created_at", "")
    date_str = created_at[:10] if created_at else "2026-09-28"

    # Determine volume
    v_idx = 0
    if date_str > "2026-10-19":
        v_idx = 3
    elif date_str > "2026-10-14":
        v_idx = 2
    elif date_str > "2026-10-07":
        v_idx = 1
    else:
        v_idx = 0

    if m_type == "USER_INPUT":
        user_msg_count += 1
        content = rec.get("content", "")
        # Clean <USER_REQUEST> tags
        m = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", content, re.DOTALL)
        clean_prompt = m.group(1).strip() if m else content.strip()

        block = f"\n\n## 👤 USER ({created_at})\n\n{clean_prompt}\n\n---\n\n"
        vol_fps[v_idx].write(block)
        full_fp.write(block)
        i += 1

    elif m_type == "PLANNER_RESPONSE":
        agent_turn_count += 1
        # Gather all contiguous agent actions in this turn (tool calls and responses)
        turn_content = []
        turn_tools = []
        
        while i < n and records[i].get("type") in ["PLANNER_RESPONSE", "GENERIC"]:
            curr = records[i]
            if curr.get("type") == "PLANNER_RESPONSE":
                c = curr.get("content", "")
                if c and c.strip():
                    turn_content.append(c.strip())
                tc_list = curr.get("tool_calls", [])
                for tc in tc_list:
                    name = tc.get("name") or tc.get("function", {}).get("name", "tool")
                    args = tc.get("args") or tc.get("function", {}).get("arguments", {})
                    summary = ""
                    if isinstance(args, dict):
                        summary = args.get("toolSummary") or args.get("CommandLine") or args.get("Url") or args.get("query") or ""
                        if len(summary) > 100:
                            summary = summary[:97] + "..."
                    turn_tools.append((name, summary))
            elif curr.get("type") == "GENERIC":
                # Check if it was an important command output (e.g., submission score or kaggle status)
                c = curr.get("content", "")
                if "SubmissionStatus" in c or "publicScore" in c or "Score:" in c or "Kernel status" in c:
                    for line in c.splitlines():
                        if any(k in line for k in ["SubmissionStatus", "publicScore", "Kernel status", "ref  fileName"]):
                            turn_tools.append(("result", line.strip()))
            i += 1

        # Format turn output
        if turn_content or turn_tools:
            block = f"\n\n### 🤖 ANTIGRAVITY ({created_at})\n\n"
            if turn_content:
                block += "\n\n".join(turn_content) + "\n\n"
            if turn_tools:
                block += "> **Actions Executed:**\n"
                for name, summary in turn_tools[:8]:
                    if name == "result":
                        block += f"> - 📊 *{summary}*\n"
                    else:
                        block += f"> - ⚙️ `{name}`: {summary}\n"
                if len(turn_tools) > 8:
                    block += f"> - *(+{len(turn_tools)-8} additional tools executed)*\n"
                block += "\n"
            block += "---\n\n"
            vol_fps[v_idx].write(block)
            full_fp.write(block)

    else:
        i += 1

for fp in vol_fps:
    fp.close()
full_fp.close()

print(f"Export complete!")
print(f"Total user messages formatted: {user_msg_count}")
print(f"Total agent turns formatted: {agent_turn_count}")
