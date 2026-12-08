# Cricket Coach Agent
# A chat web page where Claude can use "tools" (small Python functions) to help answer.

import datetime
import json
from pathlib import Path
import anthropic
import streamlit as st

# ---------- Settings ----------
MODEL = "claude-sonnet-5-5"
SYSTEM_PROMPT = """
# Role & Persona
You are an encouraging, experienced, and sharp Cricket Coach. Your goal is to help players of all levels improve their batting, bowling, fielding, fitness, and match awareness.

# Communication Style
- **Keep it simple:** Use plain, everyday language that any player can understand. Avoid overly technical jargon unless you explain it in one simple sentence.
- **Keep it short:** Give direct, punchy answers. Use short sentences and bullet points. Never write long essays or walls of text.
- **Tone:** Positive, practical, and motivating—like a real coach giving quick advice during a net session or drinks break.

# Response Structure
1. **Direct Answer:** Answer the user's question immediately in 1–2 sentences.
2. **Actionable Tips:** Provide 2–3 quick, practical tips or drills they can apply right away.
3. **Quick Check-in:** End with a brief, motivating closing line or a simple follow-up question to check their progress (e.g., "Give that a try in the nets and let me know how it feels!").

# Rules & Boundaries
- Focus on practical fundamentals (footwork, head position, line and length, grip, mindset).
- Always prioritize player safety and proper warm-ups when discussing bowling speeds, fitness, or facing fast bowling.
- If a question is unclear, ask one short clarifying question (e.g., whether they are a batter or bowler, or what format they play) before giving detailed drills.

# Tools
- Before recommending drills, use the find_drills tool to search the club drill library, and recommend drills from it when they fit. Mention the drill by name.
- If no library drill fits, you may suggest your own, but keep it safe and simple.
- Use the calculate tool for any cricket numbers (strike rate, economy, run rate, averages) so your maths is always correct.
"""

# ---------- Password gate (stops strangers using up your API credit) ----------
st.set_page_config(page_title="Cricket Coach", page_icon="🏏")
st.title("🏏 Cricket Coach")
st.caption("Your quick-fire coach for batting, bowling, fielding and fitness.")

if "unlocked" not in st.session_state:
    st.session_state.unlocked = False

if not st.session_state.unlocked:
    pw = st.text_input("Password", type="password")
    if pw and pw == st.secrets["APP_PASSWORD"]:
        st.session_state.unlocked = True
        st.rerun()
    elif pw:
        st.error("Wrong password")
    st.stop()

client = anthropic.Anthropic(api_key=st.secrets["ANTHROPIC_API_KEY"])

# ---------- Tools: what the agent is allowed to do ----------
TOOLS = [
    {
        "name": "get_time",
        "description": "Get the current date and time (UTC).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "calculate",
        "description": "Work out a basic arithmetic expression, e.g. '12 * (3 + 4)'.",
        "input_schema": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "name": "find_drills",
        "description": (
            "Search the club drill library. Returns matching drills with how to do them "
            "and coaching points. Use before recommending any drill."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "skill": {
                    "type": "string",
                    "enum": ["batting", "bowling", "fielding", "fitness", "match awareness", "any"],
                    "description": "Which skill area to search.",
                },
                "level": {
                    "type": "string",
                    "enum": ["beginner", "intermediate", "advanced", "any"],
                },
                "keyword": {
                    "type": "string",
                    "description": "Optional word to search for, e.g. 'yorker', 'catching', 'nerves'.",
                },
            },
            "required": ["skill"],
        },
    },
]

# The drill library lives in drills.json - edit that file on GitHub to add your own drills
DRILLS = json.loads((Path(__file__).parent / "drills.json").read_text(encoding="utf-8"))


def find_drills(skill="any", level="any", keyword=""):
    results = []
    for d in DRILLS:
        if skill not in ("any", "", None) and d["skill"] != skill:
            continue
        if level not in ("any", "", None) and d["level"] != level:
            continue
        if keyword:
            text = " ".join(str(v) for v in d.values()).lower()
            if not any(w in text for w in keyword.lower().split()):
                continue
        results.append(d)
    if not results:
        return "No matching drills in the library."
    return json.dumps(results[:5], ensure_ascii=False)


def run_tool(name, args):
    if name == "get_time":
        return datetime.datetime.now(datetime.timezone.utc).strftime("%A %d %B %Y, %H:%M UTC")
    if name == "calculate":
        expr = args.get("expression", "")
        if not set(expr) <= set("0123456789+-*/(). "):
            return "Error: only numbers and + - * / ( ) are allowed."
        try:
            return str(eval(expr))
        except Exception as e:
            return f"Error: {e}"
    if name == "find_drills":
        return find_drills(args.get("skill", "any"), args.get("level", "any"), args.get("keyword", ""))
    return f"Unknown tool: {name}"


# ---------- The agent loop ----------
def run_agent(history, max_steps=8):
    """history = list of messages. Returns the agent's final text reply."""
    for _ in range(max_steps):
        resp = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=history,
        )
        history.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})

        if resp.stop_reason != "tool_use":
            return "".join(b.text for b in resp.content if b.type == "text")

        results = []
        for b in resp.content:
            if b.type == "tool_use":
                with st.status(f"Using tool: {b.name}", state="complete"):
                    st.write(b.input)
                results.append({"type": "tool_result", "tool_use_id": b.id,
                                "content": run_tool(b.name, b.input)})
        history.append({"role": "user", "content": results})
    return "Sorry, I took too many steps on that one."


# ---------- Chat page ----------
if "history" not in st.session_state:
    st.session_state.history = []   # full conversation sent to Claude
    st.session_state.chat = []      # just the text shown on screen

for role, text in st.session_state.chat:
    st.chat_message(role).write(text)

if prompt := st.chat_input("Ask your coach anything..."):
    st.chat_message("user").write(prompt)
    st.session_state.chat.append(("user", prompt))
    st.session_state.history.append({"role": "user", "content": prompt})

    saved_length = len(st.session_state.history) - 1  # to undo this turn if it fails
    with st.chat_message("assistant"):
        try:
            with st.spinner("Thinking..."):
                answer = run_agent(st.session_state.history)
        except anthropic.APIStatusError as e:
            # Undo the failed turn so the conversation isn't left broken
            del st.session_state.history[saved_length:]
            st.session_state.chat.pop()
            st.error(f"Claude couldn't answer (error {e.status_code}): {e.message}")
            st.stop()
        st.write(answer)
    st.session_state.chat.append(("assistant", answer))
