# My First AI Agent
# A chat web page where Claude can use "tools" (small Python functions) to help answer.

import datetime
import anthropic
import streamlit as st

# ---------- Settings ----------
MODEL = "claude-sonnet-5-5"
SYSTEM_PROMPT = (
    "You are a friendly, helpful assistant. "
    "Use your tools whenever they help you give an accurate answer."
)

# ---------- Password gate (stops strangers using up your API credit) ----------
st.set_page_config(page_title="My First AI Agent", page_icon="🤖")
st.title("🤖 My First AI Agent")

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
]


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
        history.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})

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

if prompt := st.chat_input("Ask me anything..."):
    st.chat_message("user").write(prompt)
    st.session_state.chat.append(("user", prompt))
    st.session_state.history.append({"role": "user", "content": prompt})

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            answer = run_agent(st.session_state.history)
        st.write(answer)
    st.session_state.chat.append(("assistant", answer))
