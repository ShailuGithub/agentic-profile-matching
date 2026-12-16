"""LangGraph agent that matches resumes to a job description.

START -> parse_jd -> extract_requirements -> search_resumes -> rank_candidates
      -> generate_report -> human_feedback -> understand
understand -> apply_feedback -> search_resumes      (requirements changed)
           -> compare | explain | questions | show_resume | search_resume -> human_feedback
           -> deep_analysis -> recommend -> human_feedback   (screening rounds)
           -> END                                    (done)
"""
from __future__ import annotations

import operator
import re
import sys
import uuid
from typing import Annotated, Callable, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

import screening
import tools
from agent_tools import Requirements, build_tools
from llm import gemini_json

SEARCH_POOL = 1000  # round 1 scores every resume that meets the experience minimum
SHORTLIST = 10
DONE_WORDS = {"", "done", "exit", "quit"}
ALIASES = {"reactjs": "react", "react.js": "react", "nodejs": "node.js", "springboot": "spring boot",
           "k8s": "kubernetes", "postgres": "postgresql", "rest api": "rest apis"}


class Intent(BaseModel):
    action: Literal["refine", "compare", "explain", "questions", "show_resume", "search_resume", "screen", "done"]
    candidates: list[str] = Field(description="Names, ids or rank numbers the user mentioned")
    top_n: int = Field(description="N when the user says 'top N', otherwise 0")
    keyword: str = Field(description="The word to look for in resumes, otherwise empty")


class AgentState(TypedDict, total=False):
    messages: Annotated[list[dict], operator.add]  # conversation history
    jd: str                                        # text, or a path to a JD file
    requirements: dict                             # the agent's understanding of the job
    candidate_pool: list[dict]
    ranked: list[dict]                             # every candidate in the pool, with reasoning
    shortlist: list[dict]                          # the best of them
    previous_ranking: list[str]
    report: str
    feedback: str
    intent: dict
    analysed: list[dict]                           # round 2 results for the shortlist
    reply: str                                     # what the user is shown next


# ---------------------------------------------------------------- scoring

def normalise(skill: str) -> str:
    name = " ".join(skill.lower().split())
    return ALIASES.get(name, name)


def score_candidate(candidate: dict, requirements: dict, search_position: int, pool_size: int) -> dict:
    """70 points for must-have skills, 20 for nice-to-have, 10 for search relevance.

    Skills must match exactly, so "React Native" does not count as "React".
    """
    has = {normalise(s) for s in candidate["skills"]}
    result = {**candidate}
    points = {}
    for key, weight in (("must_have", 70), ("nice_to_have", 20)):
        wanted = requirements[key]
        matched = [s for s in wanted if normalise(s) in has]
        result[f"matched_{key}"] = matched
        result[f"missing_{key}"] = [s for s in wanted if s not in matched]
        points[key] = round(weight * (len(matched) / len(wanted) if wanted else 1), 1)
    points["search"] = round(10 * (1 - search_position / pool_size), 1)
    result["points"] = points
    result["match_score"] = round(sum(points.values()), 1)
    return result


def describe_changes(previous: list[str], shortlist: list[dict]) -> str:
    """Explain how the ranking moved after the requirements changed."""
    lines = []
    for rank, c in enumerate(shortlist, start=1):
        if c["id"] not in previous:
            lines.append(f"- {c['name']} is new at #{rank}")
        elif previous.index(c["id"]) + 1 != rank:
            lines.append(f"- {c['name']} moved from #{previous.index(c['id']) + 1} to #{rank}")
    current = {c["id"] for c in shortlist}
    dropped = len([i for i in previous if i not in current])
    if dropped:
        lines.append(f"- {dropped} candidate(s) left the shortlist")
    return "\n".join(lines) or "- No change in the ranking"


# ---------------------------------------------------------------- graph

def build_agent(search, llm: Callable = gemini_json, checkpointer=None):
    """`search` needs a .search(query, top_k, min_years) method; `llm` is (prompt, schema) -> model."""

    def toolbox(state: AgentState) -> dict:
        return build_tools(search, llm, state.get("ranked"), state.get("requirements"))

    def parse_jd(state: AgentState) -> dict:
        jd = state["jd"].strip()
        if re.fullmatch(r"[\w./\\-]+\.(txt|md|pdf|docx)", jd):
            result = toolbox(state)["read_file"].invoke({"filepath": jd})
            if not result["success"]:
                raise ValueError(result["error"])
            jd = result["content"].strip()
        if not jd:
            raise ValueError("The job description is empty")
        return {"jd": jd, "messages": [{"role": "user", "content": jd}]}

    def extract_requirements(state: AgentState) -> dict:
        return {"requirements": toolbox(state)["extract_requirements"].invoke({"jd": state["jd"]})}

    def search_resumes(state: AgentState) -> dict:
        req = state["requirements"]
        query = f"{req['role']}: {', '.join(req['must_have'] + req['nice_to_have'])}"
        return {"candidate_pool": toolbox(state)["rag_search"].invoke(
            {"query": query, "top_k": SEARCH_POOL, "min_years": req["min_years"]})}

    def rank_candidates(state: AgentState) -> dict:
        pool = state["candidate_pool"]
        scored = [score_candidate(c, state["requirements"], i, len(pool)) for i, c in enumerate(pool)]
        scored.sort(key=lambda c: (-c["match_score"], c["id"]))
        return {"ranked": scored, "shortlist": scored[:SHORTLIST]}

    def generate_report(state: AgentState) -> dict:
        req, shortlist = state["requirements"], state["shortlist"]
        lines = [f"Role: {req['role']} | minimum {req['min_years']} years",
                 f"Must have: {', '.join(req['must_have']) or '-'}",
                 f"Nice to have: {', '.join(req['nice_to_have']) or '-'}", ""]
        if not shortlist:
            lines.append("No candidate meets the minimum experience. Try lowering it.")
        for rank, c in enumerate(shortlist, start=1):
            lines.append(f"{rank:>2}. {c['name']} ({c['id']}) - {c['match_score']}/100, {c['years']} yrs")
            lines.append(f"    Has: {', '.join(c['matched_must_have'] + c['matched_nice_to_have']) or '-'}")
            if c["missing_must_have"]:
                lines.append(f"    Missing must-have: {', '.join(c['missing_must_have'])}")
        if state.get("previous_ranking"):
            lines += ["", "What changed:", describe_changes(state["previous_ranking"], shortlist)]
        report = "\n".join(lines)
        return {"report": report, "reply": report, "messages": [{"role": "assistant", "content": report}]}

    def human_feedback(state: AgentState) -> dict:
        # The graph pauses here until it is resumed with the recruiter's reply.
        reply = interrupt({"reply": state["reply"]})
        return {"feedback": reply.strip(), "messages": [{"role": "user", "content": reply}]}

    def understand(state: AgentState) -> dict:
        if state["feedback"].lower() in DONE_WORDS:
            return {"intent": {"action": "done"}}
        names = [f"#{i} {c['name']}" for i, c in enumerate(state["shortlist"], start=1)]
        try:
            intent = llm(
                "Classify the recruiter's message.\n"
                "refine: find candidates, or change skills or experience\n"
                "compare: compare candidates side by side\n"
                "explain: why one ranks above another\n"
                "questions: interview questions for a candidate\n"
                "show_resume: see a candidate's resume\n"
                "search_resume: check whether resumes mention a word\n"
                "screen: run the full screening and give hire / no-hire recommendations\n"
                "done: finish\n\n"
                f"Current shortlist: {names}\nMessage: {state['feedback']}", Intent)
        except Exception as error:  # noqa: BLE001 - keep the chat alive
            return {"intent": {"action": "error"}, "reply": f"The model is unavailable: {error}"}
        return {"intent": intent.model_dump()}

    def apply_feedback(state: AgentState) -> dict:
        try:
            updated = llm("Update these hiring requirements using the recruiter's message. "
                          "Change only what it asks for.\n\n"
                          f"Current: {state['requirements']}\nMessage: {state['feedback']}", Requirements)
        except Exception as error:  # noqa: BLE001
            return {"reply": f"The model is unavailable, nothing changed: {error}"}
        return {"requirements": updated.model_dump(), "reply": "",
                "previous_ranking": [c["id"] for c in state["shortlist"]]}

    def chosen(state: AgentState, needed: int) -> tuple[list[dict], str]:
        """The candidates the message refers to, or a reply explaining what is wrong."""
        intent = state["intent"]
        if intent["top_n"] > 0:
            return state["ranked"][:intent["top_n"]], ""
        found, problems = tools.resolve_candidates(intent["candidates"], state["ranked"])
        if not problems and len(found) < needed:
            problems = [f"Please name at least {needed} candidate(s)."]
        return found, "\n".join(problems)

    def answer(text: str) -> dict:
        return {"reply": text, "messages": [{"role": "assistant", "content": text}]}

    def compare(state: AgentState) -> dict:
        found, problem = chosen(state, 2)
        return answer(problem or toolbox(state)["compare_candidates"].invoke(
            {"candidate_ids": [c["id"] for c in found]}))

    def explain(state: AgentState) -> dict:
        found, problem = chosen(state, 2)
        return answer(problem or tools.explain_ranking(found[0], found[1]))

    def questions(state: AgentState) -> dict:
        found, problem = chosen(state, 1)
        if problem:
            return answer(problem)
        try:
            return answer(toolbox(state)["generate_interview_questions"].invoke({"candidate_id": found[0]["id"]}))
        except Exception as error:  # noqa: BLE001
            return answer(f"The model is unavailable: {error}")

    def show_resume(state: AgentState) -> dict:
        found, problem = chosen(state, 1)
        if problem:
            return answer(problem)
        resume = toolbox(state)["read_file"].invoke({"filepath": f"resumes/{found[0]['file']}"})
        return answer(resume["content"] if resume["success"] else resume["error"])

    def search_resume(state: AgentState) -> dict:
        keyword = state["intent"]["keyword"].strip()
        if not keyword:
            return answer("Which word should I look for?")
        if state["intent"]["candidates"] or state["intent"]["top_n"] > 0:
            found, problem = chosen(state, 1)
            if problem:
                return answer(problem)
        else:
            found = state["shortlist"]
        finder = toolbox(state)["search_in_file"]
        lines = [f'Searching for "{keyword}":']
        for c in found:
            result = finder.invoke({"filepath": f"resumes/{c['file']}", "keyword": keyword})
            if not result["success"]:
                lines.append(f"{c['name']}: {result['error']}")
                continue
            lines.append(f"{c['name']}: {result['match_count']} match(es)")
            lines += [f"    line {m['line']}: ...{m['context']}..." for m in result["matches"][:2]]
        return answer("\n".join(lines))

    def deep_analysis(state: AgentState) -> dict:
        if not state["shortlist"]:
            return answer("There is nobody to screen. Try lowering the minimum experience.")
        try:
            analysed = screening.deep_analysis(state["shortlist"], state["requirements"], llm)
        except Exception as error:  # noqa: BLE001
            return {**answer(f"Screening could not finish: {error}"), "analysed": []}
        return {"analysed": analysed}

    def recommend(state: AgentState) -> dict:
        report = screening.build_report(state["analysed"], state["requirements"], len(state["ranked"]),
                                        len(search.profiles))
        saved = toolbox(state)["write_file"].invoke(
            {"filepath": "reports/screening_report.md", "content": report})
        note = f"\n\nSaved to {saved['path']}" if saved["success"] else f"\n\nNot saved: {saved['error']}"
        return answer(report + note)

    graph = StateGraph(AgentState)
    for node in (parse_jd, extract_requirements, search_resumes, rank_candidates, generate_report,
                 human_feedback, understand, apply_feedback, compare, explain, questions, show_resume,\
                 deep_analysis, recommend, search_resume):
        graph.add_node(node.__name__, node)
    for source, target in ((START, "parse_jd"), ("parse_jd", "extract_requirements"),
                           ("extract_requirements", "search_resumes"), ("search_resumes", "rank_candidates"),
                           ("rank_candidates", "generate_report"), ("generate_report", "human_feedback"),
                           ("human_feedback", "understand"), ("compare", "human_feedback"),
                           ("explain", "human_feedback"), ("questions", "human_feedback"),
                           ("show_resume", "human_feedback"), ("recommend", "human_feedback"), ("search_resume", "human_feedback")):
        graph.add_edge(source, target)
    routes = {"refine": "apply_feedback", "compare": "compare", "explain": "explain",
              "questions": "questions", "show_resume": "show_resume",
              "screen": "deep_analysis", "search_resume": "search_resume", "error": "human_feedback", "done": END}
    graph.add_conditional_edges("understand", lambda state: routes[state["intent"]["action"]],
                                list(routes.values()))
    # A failed update leaves a message in `reply`; otherwise search again.
    graph.add_conditional_edges("apply_feedback",
                                lambda state: "human_feedback" if state["reply"] else "search_resumes",
                                ["human_feedback", "search_resumes"])
    graph.add_conditional_edges("deep_analysis",
                                lambda state: "recommend" if state.get("analysed") else "human_feedback",
                                ["recommend", "human_feedback"])
    return graph.compile(checkpointer=checkpointer or InMemorySaver())


def main() -> None:
    from resume_search import ResumeSearch

    agent = build_agent(ResumeSearch())
    config = {"configurable": {"thread_id": uuid.uuid4().hex}}
    jd = sys.argv[1] if len(sys.argv) > 1 else "jds/frontend_react.txt"
    state = agent.invoke({"jd": jd}, config)
    while "__interrupt__" in state:
        print("\n" + state["__interrupt__"][0].value["reply"])
        try:
            reply = input("\nYou (or 'done'): ")
        except EOFError:
            reply = "done"
        state = agent.invoke(Command(resume=reply), config)


if __name__ == "__main__":
    main()
