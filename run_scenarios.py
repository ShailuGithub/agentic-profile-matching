"""Run the test conversations against the real model and record them in docs/.

    python run_scenarios.py
"""
import uuid
from pathlib import Path

from langgraph.types import Command

from matching_agent import build_agent
from resume_search import ResumeSearch

SCENARIOS = {
    "Search, compare and explain": [
        "Find me candidates with React and 3+ years experience",
        "Compare the top 3 matches side by side",
        "Why did John rank higher than Jane?"],
    "Changing requirements mid-conversation": [
        "jds/frontend_react.txt",
        "Raise the minimum to 8 years and make Next.js a must have",
        "Drop Next.js again, it is only nice to have"],
    "Full screening with hire / no-hire": [
        "jds/java_backend.txt",
        "Run the full screening and give hire or no-hire recommendations"],
    "Interview preparation": [
        "jds/java_backend.txt",
        "Write interview questions for the top candidate",
        "Show me the resume of candidate 2",
        "Does candidate 1 mention Kafka?"],
    "Wrong premise and unknown names": [
        "jds/frontend_react.txt",
        "Why is Imran ranked above John?",
        "Write interview questions for Zara"],
    "Requirements nobody fully meets": [
        "Find me a developer with React, Kubernetes, Spark and 11+ years experience",
        "Lower the minimum experience to 5 years"],
}


def main() -> None:
    search = ResumeSearch()
    out = ["# Test conversations", "", "Recorded from real runs with `python run_scenarios.py`. "
           "Long replies are shortened to their first 30 lines."]
    for number, (title, turns) in enumerate(SCENARIOS.items(), start=1):
        agent = build_agent(search)
        config = {"configurable": {"thread_id": uuid.uuid4().hex}}
        out += ["", f"## {number}. {title}"]
        state = None
        for turn in turns:
            state = agent.invoke({"jd": turn} if state is None else Command(resume=turn), config)
            reply = state["__interrupt__"][0].value["reply"].splitlines()
            if len(reply) > 30:
                reply = reply[:30] + ["..."]
            out += ["", f"**Recruiter:** {turn}", "", "```", *reply, "```"]
        print(f"done: {title}")
    Path("docs/test_conversations.md").write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
