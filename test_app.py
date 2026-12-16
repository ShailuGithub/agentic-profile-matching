"""Web page tests: the real graph with a fake model and fake search."""
import pytest
from streamlit.testing.v1 import AppTest

import matching_agent
import resume_search
from test_matching_agent import FakeSearch, fake_llm


@pytest.fixture
def page(monkeypatch):
    real_build = matching_agent.build_agent
    monkeypatch.setattr(resume_search, "ResumeSearch", FakeSearch)
    monkeypatch.setattr(matching_agent, "build_agent", lambda search: real_build(search, fake_llm))
    import streamlit as st

    st.cache_resource.clear()
    return AppTest.from_file("app.py", default_timeout=30).run()


def test_start_then_follow_up(page):
    page.chat_input[0].set_value("Frontend developer").run()
    assert "Person c1" in page.code[0].value
    page.chat_input[0].set_value("compare the top 2").run()
    assert "Candidate" in page.code[1].value
    assert not page.exception


def test_sample_button_starts_and_done_finishes(page):
    page.sidebar.button[1].click().run()
    assert page.session_state["started"]
    page.chat_input[0].set_value("done").run()
    assert page.session_state["finished"] and page.chat_input[0].disabled


def test_suggestion_button_asks_in_the_same_conversation(page):
    page.chat_input[0].set_value("Frontend developer").run()
    thread = page.session_state["thread"]
    next(b for b in page.sidebar.button if b.label == "Compare the top 3 matches").click().run()
    assert page.session_state["thread"] == thread
    assert page.session_state["history"][-2] == ("user", "Compare the top 3 matches")
    assert not page.exception
