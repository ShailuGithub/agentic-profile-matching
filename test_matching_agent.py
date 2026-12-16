"""Graph tests with a fake model and fake search, so they need no API key."""
import re

import pytest
from langgraph.types import Command

from agent_tools import build_tools
from matching_agent import Intent, Requirements, build_agent, score_candidate
from screening import Assessment, Assessments, decide, proven_skills
from tools import Question, Questions, resolve_candidates


def candidate(cid, years, skills):
    return {"id": cid, "name": f"Person {cid}", "title": "Developer", "years": years,
            "skills": skills, "file": f"{cid}.txt"}


class FakeSearch:
    profiles = {"c1": {}, "c2": {}, "c3": {}}
    people = [candidate("c1", 6, ["React", "TypeScript"]), candidate("c2", 4, ["React Native"]),
              candidate("c3", 8, ["React", "Redux"])]

    def search(self, query, top_k=10, min_years=0):
        return [p for p in self.people if p["years"] >= min_years][:top_k]


def fake_llm(prompt, schema):
    if schema is Intent:
        message = prompt.rsplit("Message: ", 1)[1]
        action = next((a for word, a in (("compare", "compare"), ("why", "explain"), ("question", "questions"),
                                         ("resume", "show_resume"),
                                         ("screen", "screen"), ("mention", "search_resume")) if word in message.lower()), "refine")
        names = [n for n in ("c1", "c2", "c3", "Nobody") if n in message]
        return Intent(action=action, candidates=names, top_n=2 if "top 2" in message else 0,
                      keyword="Kafka" if "Kafka" in message else "")
    if schema is Assessments:
        return Assessments(assessments=[Assessment(candidate_id=c, depth=5, strengths=["x"], gaps=["y"],
                                                   suggestion="z") for c in re.findall(r"<resume id='(\w+)'>", prompt)])
    if schema is Questions:
        return Questions(questions=[Question(question="Explain hooks.", checks="React depth")])
    must = ["React", "Redux"] if "Message: add Redux" in prompt else ["React", "TypeScript"]
    return Requirements(role="Frontend", must_have=must, nice_to_have=[], min_years=3)


def start(jd="Frontend developer"):
    agent = build_agent(FakeSearch(), fake_llm)
    config = {"configurable": {"thread_id": "t"}}
    return agent, config, agent.invoke({"jd": jd}, config)


def test_react_native_is_not_react():
    requirements = {"must_have": ["React"], "nice_to_have": []}
    result = score_candidate(candidate("c2", 4, ["React Native"]), requirements, 0, 1)
    assert result["missing_must_have"] == ["React"]


def test_agent_ranks_then_waits_for_feedback():
    _, _, state = start()
    assert "__interrupt__" in state
    assert [c["id"] for c in state["shortlist"]] == ["c1", "c3", "c2"]


def test_feedback_reranks_and_explains():
    agent, config, _ = start()
    state = agent.invoke(Command(resume="add Redux"), config)
    assert state["shortlist"][0]["id"] == "c3"
    assert "Person c3 moved from #2 to #1" in state["report"]
    assert "__interrupt__" in state


def test_done_ends_the_conversation():
    agent, config, _ = start()
    state = agent.invoke(Command(resume="done"), config)
    assert "__interrupt__" not in state
    assert len(state["messages"]) == 3


def say(message):
    agent, config, _ = start()
    return agent.invoke(Command(resume=message), config)


def test_compare_top_two():
    state = say("compare the top 2")
    assert "Person c1" in state["reply"] and "Person c3" in state["reply"]
    assert "Person c2" not in state["reply"]
    assert "__interrupt__" in state


def test_why_answer_matches_the_scores():
    state = say("why is c3 above c1?")
    assert state["reply"].startswith("Person c1 (")
    assert "Only Person c1 has: TypeScript" in state["reply"]


def test_unknown_name_is_reported_not_guessed():
    assert 'could not find "Nobody"' in say("interview question for Nobody")["reply"]


def test_shared_first_name_asks_which_one():
    ranked = [{"id": "a", "name": "Imran Nair"}, {"id": "b", "name": "Imran Gupta"}]
    found, problems = resolve_candidates(["Imran"], ranked)
    assert not found and "several people" in problems[0]


def test_model_failure_keeps_the_chat_alive():
    def broken(prompt, schema):
        if schema is Requirements and "Current:" not in prompt:
            return fake_llm(prompt, schema)
        raise RuntimeError("503")

    agent = build_agent(FakeSearch(), broken)
    config = {"configurable": {"thread_id": "t"}}
    agent.invoke({"jd": "Frontend developer"}, config)
    state = agent.invoke(Command(resume="add Redux"), config)
    assert "unavailable" in state["reply"] and "__interrupt__" in state


def test_screen_route_runs_both_rounds(monkeypatch):
    agent, config, _ = start()
    resume = {"success": True, "content": "EXPERIENCE\nBuilt React apps.\nEDUCATION\n"}
    monkeypatch.setattr("fs_tools.read_file", lambda path: resume)
    monkeypatch.setattr("fs_tools.write_file", lambda path, text: {"success": True, "path": path})
    state = agent.invoke(Command(resume="screen them"), config)
    assert "# Screening report" in state["reply"] and "__interrupt__" in state
    assert state["analysed"][0]["unproven"] == ["TypeScript"]


def test_proven_skills_needs_work_history_and_whole_words():
    resume = "SKILLS\nJava, React\nEXPERIENCE\nUsed JavaScript.\nEDUCATION\n"
    assert proven_skills(resume, ["Java", "React", "JavaScript"]) == ["JavaScript"]


@pytest.mark.parametrize("missing, unproven, score, verdict", [
    ([], [], 80, "HIRE"), ([], [], 70, "BORDERLINE"), ([], ["SQL"], 95, "BORDERLINE"),
    (["SQL"], ["SQL"], 90, "BORDERLINE"), (["SQL", "Java"], [], 90, "NO HIRE"), ([], [], 50, "NO HIRE")])
def test_decision_rules(missing, unproven, score, verdict):
    assert decide({"missing_must_have": missing, "unproven": unproven, "final_score": score}) == verdict


def test_keyword_question_uses_search_in_file(monkeypatch):
    seen = []

    def fake_search(path, keyword, context_chars=60):
        seen.append((path, keyword))
        return {"success": True, "match_count": 1, "matches": [{"line": 3, "context": "used Kafka"}]}

    monkeypatch.setattr("fs_tools.search_in_file", fake_search)
    state = say("does c1 mention Kafka?")
    assert seen == [("resumes/c1.txt", "Kafka")]
    assert "Person c1: 1 match(es)" in state["reply"]


def test_tools_have_the_names_and_inputs_in_the_brief():
    box = build_tools(FakeSearch(), fake_llm)
    assert list(box["extract_requirements"].args) == ["jd"]
    assert list(box["compare_candidates"].args) == ["candidate_ids"]
    assert list(box["generate_interview_questions"].args) == ["candidate_id"]
    assert "Not in the current ranking" in box["compare_candidates"].invoke({"candidate_ids": ["zz"]})


@pytest.mark.parametrize("reference", ["#1 Imran Nair", "1. Imran Nair", "Imran Nair (c099)", "#1", "c099"])
def test_reference_styles_the_model_uses(reference):
    ranked = [{"id": "c099", "name": "Imran Nair"}, {"id": "c091", "name": "Imran Gupta"}]
    found, problems = resolve_candidates([reference], ranked)
    assert [c["id"] for c in found] == ["c099"] and not problems
