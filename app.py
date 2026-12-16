"""Web chat for the agent:  streamlit run app.py

It only drives the graph in matching_agent.py; no matching logic lives here.
"""
import uuid
from pathlib import Path

import streamlit as st
from langgraph.types import Command

from matching_agent import build_agent
from resume_search import ResumeSearch

SAMPLES = {"Frontend (React) job": "jds/frontend_react.txt", "Java backend job": "jds/java_backend.txt"}
SUGGESTIONS = ["Compare the top 3 matches", "Why did John rank higher than Jane?",
               "Write interview questions for Jane", "Does John mention Redux?",
               "Run the full screening", "Raise the minimum to 8 years"]


@st.cache_resource(show_spinner="Loading and indexing the resumes...")
def get_agent():
    # One agent for the app; each browser session has its own thread_id, so chats stay separate.
    return build_agent(ResumeSearch())


def scroll_to_latest(count: int) -> None:
    """Move the page to the newest answer. `count` changes the script so it runs after every reply."""
    # Scroll the page container fully down, so the chat box does not cover the end of the answer.
    st.html(f"""<div id="latest"></div>
<script>
// reply {count}
setTimeout(() => {{
  let box = document.getElementById("latest")?.parentElement;
  while (box && !(box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY))) {{
    box = box.parentElement;
  }}
  box?.scrollTo({{top: box.scrollHeight, behavior: "smooth"}});
}}, 400);
</script>""", unsafe_allow_javascript=True)


def new_conversation() -> None:
    st.session_state.update(thread=uuid.uuid4().hex, history=[], started=False, finished=False)


def send(message: str) -> None:
    """Start the graph with a job description, or resume it with a follow-up."""
    state = st.session_state
    state.history.append(("user", message))
    request = Command(resume=message) if state.started else {"jd": message}
    try:
        result = get_agent().invoke(request, {"configurable": {"thread_id": state.thread}})
    except Exception as error:  # noqa: BLE001 - show the problem instead of a stack trace
        state.history.append(("assistant", f"Something went wrong: {error}"))
        if not state.started:
            state.thread = uuid.uuid4().hex
        return
    state.started = True
    if "__interrupt__" in result:
        state.history.append(("assistant", result["__interrupt__"][0].value["reply"]))
    else:
        state.finished = True
        state.history.append(("assistant", "Conversation finished."))


def show(role: str, text: str) -> None:
    with st.chat_message(role):
        if role == "user":
            st.text(text)
        elif text.startswith("# Screening report"):
            st.markdown(text)
        else:
            st.code(text, language=None, wrap_lines=True)  # keeps the columns lined up


st.set_page_config(page_title="Agentic Profile Matching", layout="wide")
st.title("Agentic Profile Matching")
if "thread" not in st.session_state:
    new_conversation()

pending = None
with st.sidebar:
    st.button("New conversation", on_click=new_conversation, use_container_width=True)
    if not st.session_state.started:
        st.caption("Start with a sample job")
        for label, path in SAMPLES.items():
            if st.button(label, use_container_width=True):
                pending = (Path(__file__).parent / path).read_text(encoding="utf-8")
    else:
        st.caption("Try asking")
        for question in SUGGESTIONS:  # a click asks it in the same conversation
            if st.button(question, use_container_width=True, disabled=st.session_state.finished):
                pending = question

typed = st.chat_input("Ask a follow-up" if st.session_state.started else "Paste a job description or type a request",
                      disabled=st.session_state.finished)
message = pending or typed
if message:
    with st.spinner("Working..."):
        send(message)
    st.rerun()  # redraw the sidebar and chat box for the new state
for role, text in st.session_state.history:
    show(role, text)
if st.session_state.history:
    scroll_to_latest(len(st.session_state.history))
