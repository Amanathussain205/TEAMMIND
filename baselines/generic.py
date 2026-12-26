"""Baseline 1, Generic LLM: the same model as TeamMind, with no company documents.

It shows what the documents add. The model may say that it does not know, so an invented answer
is its own choice.
"""

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.rag.chain import (
    NO_ANSWER,
    TEAM_NAMES,
    RagAnswer,
    format_date,
    get_llm,
    reference_date,
)

SYSTEM_PROMPT = """You are a helpful assistant for the {team_name} team at Nimbleleaf Software.

Today's date is {today}. Use it when a question depends on the current date (late, upcoming, still valid).

- If you do not know the answer, reply with exactly: {no_answer}
- Be concise and specific."""

PROMPT = ChatPromptTemplate.from_messages([("system", SYSTEM_PROMPT), ("human", "{question}")])


def answer(question: str, team_id: str) -> RagAnswer:
    chain = PROMPT | get_llm() | StrOutputParser()
    text = chain.invoke({
        "team_name": TEAM_NAMES[team_id], "today": format_date(reference_date()),
        "no_answer": NO_ANSWER, "question": question,
    }).strip()
    known = NO_ANSWER.lower() not in text.lower()
    return RagAnswer(team_id=team_id, question=question, answer=text if known else NO_ANSWER, answered=known,
                     fallback_reason=None if known else "not_known", top_score=None, sources=[])
