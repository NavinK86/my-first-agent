# Cricket Coach Agent
# A chat web page where Claude coaches cricket players, uses "tools" (small Python
# functions) and remembers each player between visits using a database.

import datetime
import json
import ssl
from pathlib import Path
from urllib.parse import unquote, urlparse

import anthropic
import pg8000.native
import streamlit as st

# ---------- Settings ----------
MODEL = "claude-sonnet-5-5"
KEEP_MESSAGES = 30   # how much recent chat to remember per player
MAX_NOTES = 50       # most notes the coach keeps per player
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

# Memory
- You coach the same players over many sessions. Your notes about this player from earlier sessions are listed at the end.
- Use those notes to personalise advice (e.g. their role, level, goals, injuries) without asking again for things you already know.
- When the player tells you something worth remembering for future sessions (their role, level, format, goals, injuries, what they're working on, progress made), save it with the remember_about_player tool: one short fact per note.
- Don't save small talk, and don't tell the player every time you save a note.
"""

st.set_page_config(page_title="Cricket Coach", page_icon="🏏")
st.title("🏏 Cricket Coach")
st.caption("Your quick-fire coach for batting, bowling, fielding and fitness.")

client = anthropic.Anthropic(api_key=st.secrets["ANTHROPIC_API_KEY"])


# ---------- Database: where each player's memory is stored ----------
def db():
    """Open a connection to the database using DATABASE_URL from Streamlit Secrets."""
    u = urlparse(st.secrets["DATABASE_URL"])
    use_ssl = st.secrets.get("DATABASE_SSL", True)
    return pg8000.native.Connection(
        user=unquote(u.username),
        password=unquote(u.password or ""),
        host=u.hostname,
        port=u.port or 5432,
        database=u.path.lstrip("/"),
        ssl_context=ssl.create_default_context() if use_ssl else None,
    )


@st.cache_resource
def setup_database():
    """Create the players table the first time the app runs."""
    con = db()
    con.run(
        "CREATE TABLE IF NOT EXISTS players ("
        " username TEXT PRIMARY KEY,"
        " notes TEXT NOT NULL DEFAULT '[]',"
        " history TEXT NOT NULL DEFAULT '[]',"
        " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    con.close()
    return True


def load_player(username):
    con = db()
    rows = con.run("SELECT notes, history FROM players WHERE username = :u", u=username)
    if not rows:
        con.run("INSERT INTO players (username) VALUES (:u)", u=username)
        rows = [["[]", "[]"]]
    con.close()
    return json.loads(rows[0][0]), json.loads(rows[0][1])


def save_player(username, notes, history):
    con = db()
    con.run(
        "UPDATE players SET notes = :n, history = :h, updated_at = now() WHERE username = :u",
        n=json.dumps(notes, ensure_ascii=False),
        h=json.dumps(history, ensure_ascii=False),
        u=username,
    )
    con.close()


def trim_history(history, keep=KEEP_MESSAGES):
    """Keep only recent messages, always starting at a question the player typed."""
    def is_question(m):
        return m["role"] == "user" and isinstance(m["content"], str)

    if len(history) <= keep:
        return history
    cut = history[-keep:]
    while cut and not is_question(cut[0]):
        cut = cut[1:]
    if not cut:  # fall back to the last question asked
        last = max(i for i, m in enumerate(history) if is_question(m))
        cut = history[last:]
    return cut


def visible_chat(history):
    """Turn the saved conversation into the text bubbles shown on screen."""
    for m in history:
        if m["role"] == "user" and isinstance(m["content"], str):
            yield "user", m["content"]
        elif m["role"] == "assistant":
            text = "".join(b.get("text", "") for b in m["content"] if b.get("type") == "text")
            if text.strip():
                yield "assistant", text


setup_database()

# ---------- Login: each player has their own name and PIN (set in Streamlit Secrets) ----------
if "player" not in st.session_state:
    with st.form("login"):
        name = st.text_input("Your name")
        pin = st.text_input("PIN", type="password")
        submitted = st.form_submit_button("Log in")
    if submitted:
        key = name.strip().lower()
        players = st.secrets["players"]
        if key in players and str(players[key]) == pin.strip():
            st.session_state.player = key
            st.session_state.notes, st.session_state.history = load_player(key)
            st.rerun()
        else:
            st.error("Name or PIN not recognised. Ask your coach for your login.")
    st.stop()

player = st.session_state.player

# ---------- Sidebar: who's logged in and what the coach remembers ----------
with st.sidebar:
    st.write(f"Logged in as **{player.title()}**")
    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()
    st.subheader("What your coach remembers")
    if st.session_state.notes:
        for n in st.session_state.notes:
            st.write(f"- {n}")
    else:
        st.write("Nothing yet. Tell the coach about your game!")
    if st.button("Start a new chat"):
        st.session_state.history = []
        save_player(player, st.session_state.notes, [])
        st.rerun()
    if st.button("Forget everything about me"):
        st.session_state.notes, st.session_state.history = [], []
        save_player(player, [], [])
        st.rerun()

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
    {
        "name": "remember_about_player",
        "description": (
            "Save one short fact about this player for future sessions, e.g. "
            "'Opening batter, plays club T20' or 'Working on front-foot drive'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"note": {"type": "string"}},
            "required": ["note"],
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
    if name == "remember_about_player":
        note = args.get("note", "").strip()
        if note:
            st.session_state.notes = (st.session_state.notes + [note])[-MAX_NOTES:]
            save_player(player, st.session_state.notes, st.session_state.history)
        return "Saved."
    return f"Unknown tool: {name}"


# ---------- The agent loop ----------
def run_agent(history, max_steps=8):
    """history = list of messages. Returns the agent's final text reply."""
    notes = st.session_state.notes
    system = (
        SYSTEM_PROMPT
        + f"\n# This player\nYou are coaching {player.title()}.\n"
        + ("Your notes about them:\n" + "\n".join(f"- {n}" for n in notes) if notes
           else "You have no notes about them yet. Get to know their game.")
    )
    for _ in range(max_steps):
        resp = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=system,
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
if not st.session_state.history:
    st.chat_message("assistant").write(
        f"Hi {player.title()}! What are we working on today: batting, bowling, fielding or fitness?"
    )

for role, text in visible_chat(st.session_state.history):
    st.chat_message(role).write(text)

if prompt := st.chat_input("Ask your coach anything..."):
    st.chat_message("user").write(prompt)
    saved_length = len(st.session_state.history)  # to undo this turn if it fails
    st.session_state.history.append({"role": "user", "content": prompt})

    with st.chat_message("assistant"):
        try:
            with st.spinner("Thinking..."):
                answer = run_agent(st.session_state.history)
        except anthropic.APIStatusError as e:
            # Undo the failed turn so the conversation isn't left broken
            del st.session_state.history[saved_length:]
            st.error(f"Claude couldn't answer (error {e.status_code}): {e.message}")
            st.stop()
        st.write(answer)

    st.session_state.history = trim_history(st.session_state.history)
    save_player(player, st.session_state.notes, st.session_state.history)
