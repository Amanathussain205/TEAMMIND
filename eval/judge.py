"""LLM judge for the evaluation: grades answers by meaning, not exact wording.

Two checks, each one structured-output call to the judge model:

    judge_correctness(question, gold_answer, key_facts, answer) -> CorrectnessResult
        Does the answer state every key fact? "four hours" counts as "4 hours".
    judge_faithfulness(answer, context_chunks) -> FaithfulnessResult
        Is every claim in the answer supported by the retrieved chunks? (no hallucination)

The model only reports per-fact and per-claim verdicts; the scores are computed here in
code, so one bad overall judgement from the model can't flip a result.

Judge model: JUDGE_MODEL in .env, or LLM_MODEL if it is empty. A model grading its own
answers tends to be lenient, so the final results should use a stronger judge model and a
manual spot-check of about 20 verdicts (see DECISIONS.md).
"""

from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.core.config import settings

# ---------------------------------------------------------------- model output schemas


class FactVerdict(BaseModel):
    fact: str = Field(description="The key fact, copied exactly as given.")
    present: bool = Field(description="True if the answer states this fact (same meaning, any wording).")


class CorrectnessVerdict(BaseModel):
    facts: list[FactVerdict] = Field(description="One verdict per key fact, in the order given.")
    contradicts_reference: bool = Field(
        description="True if the answer states something that conflicts with the reference answer."
    )
    reason: str = Field(description="One or two sentences explaining the verdict.")


class ClaimVerdict(BaseModel):
    claim: str = Field(description="One factual claim from the answer, in a few words.")
    supported: bool = Field(description="True if the context states this claim or it follows directly from it.")


class FaithfulnessVerdict(BaseModel):
    claims: list[ClaimVerdict] = Field(description="Every factual claim in the answer.")
    reason: str = Field(description="One or two sentences naming any unsupported claim.")


# ---------------------------------------------------------------- scored results


class CorrectnessResult(BaseModel):
    correct: bool
    key_fact_recall: float
    missing_facts: list[str]
    contradicts_reference: bool
    reason: str


class FaithfulnessResult(BaseModel):
    faithfulness: float | None  # supported claims / all claims; None when the answer makes no claims
    faithful: bool
    unsupported_claims: list[str]
    reason: str


# ---------------------------------------------------------------- prompts

CORRECTNESS_SYSTEM = """You grade answers from a company assistant against a reference answer.

For each key fact, decide whether the answer states it.
- Present: the answer says the same thing, in any wording. "four hours" = "4 hours",
  "the app is down" = "app down", "shops and branches" = "shops/branches".
- Missing: the answer leaves it out, only hints at it vaguely, or gives a different value
  (a different number, name, date or rule).
- Extra correct detail in the answer is fine and does not make a fact missing.

Set contradicts_reference to true only if the answer states something that conflicts with
the reference answer.

Judge only the text you are given. Do not use outside knowledge.
Return the key facts in the same order and with the same text as given."""

CORRECTNESS_HUMAN = """Question:
{question}

Reference answer:
{gold_answer}

Key facts:
{key_facts}

Answer to grade:
{answer}"""

FAITHFULNESS_SYSTEM = """You check whether a company assistant's answer is supported by the context it was given.

1. Split the answer into its factual claims (names, numbers, dates, rules, steps, recommendations).
2. For each claim, decide whether the context states it or it follows directly from the context.

Not claims, so leave them out: citation markers like [1], greetings, and statements that some
information is unavailable or should be verified.

Judge only against the context. A claim that is true in the real world but not in the context
is unsupported."""

FAITHFULNESS_HUMAN = """Context:
{context}

Answer to check:
{answer}"""

CORRECTNESS_PROMPT = ChatPromptTemplate.from_messages([("system", CORRECTNESS_SYSTEM), ("human", CORRECTNESS_HUMAN)])
FAITHFULNESS_PROMPT = ChatPromptTemplate.from_messages([("system", FAITHFULNESS_SYSTEM), ("human", FAITHFULNESS_HUMAN)])


def judge_model_name() -> str:
    return settings.judge_model or settings.llm_model


@lru_cache
def get_judge() -> BaseChatModel:
    return init_chat_model(judge_model_name(), model_provider="openai", api_key=settings.openai_api_key)


# ---------------------------------------------------------------- scoring (plain code, unit-tested)


def score_correctness(verdict: CorrectnessVerdict, key_facts: list[str]) -> CorrectnessResult:
    """Turn per-fact verdicts into a score. Facts are matched by position, then by text."""
    by_text = {v.fact.strip().lower(): v.present for v in verdict.facts}
    present = []
    for i, fact in enumerate(key_facts):
        if i < len(verdict.facts) and verdict.facts[i].fact.strip().lower() == fact.strip().lower():
            present.append(verdict.facts[i].present)
        else:
            # Reordered or reworded by the model: fall back to text match; not found counts as missing.
            present.append(by_text.get(fact.strip().lower(), False))

    missing = [f for f, ok in zip(key_facts, present) if not ok]
    recall = round(sum(present) / len(key_facts), 3) if key_facts else 1.0
    return CorrectnessResult(
        correct=not missing and not verdict.contradicts_reference,
        key_fact_recall=recall,
        missing_facts=missing,
        contradicts_reference=verdict.contradicts_reference,
        reason=verdict.reason,
    )


def score_faithfulness(verdict: FaithfulnessVerdict) -> FaithfulnessResult:
    unsupported = [c.claim for c in verdict.claims if not c.supported]
    total = len(verdict.claims)
    return FaithfulnessResult(
        faithfulness=round((total - len(unsupported)) / total, 3) if total else None,
        faithful=not unsupported,
        unsupported_claims=unsupported,
        reason=verdict.reason,
    )


def format_chunks(chunks: list[str]) -> str:
    return "\n\n".join(f"[{i}]\n{text}" for i, text in enumerate(chunks, start=1))


# ---------------------------------------------------------------- judge calls


def judge_correctness(question: str, gold_answer: str, key_facts: list[str], answer: str) -> CorrectnessResult:
    chain = CORRECTNESS_PROMPT | get_judge().with_structured_output(CorrectnessVerdict)
    verdict = chain.invoke({
        "question": question,
        "gold_answer": gold_answer,
        "key_facts": "\n".join(f"- {fact}" for fact in key_facts),
        "answer": answer,
    })
    return score_correctness(verdict, key_facts)


def judge_faithfulness(answer: str, context_chunks: list[str]) -> FaithfulnessResult:
    chain = FAITHFULNESS_PROMPT | get_judge().with_structured_output(FaithfulnessVerdict)
    verdict = chain.invoke({"context": format_chunks(context_chunks), "answer": answer})
    return score_faithfulness(verdict)


if __name__ == "__main__":
    # Quick check on the TM-013 miss from the v0.1 baseline: strict matching failed it on wording.
    result = judge_correctness(
        question="What does P1 mean, and what is its fix target?",
        gold_answer="App down or data lost; fix within 4 hours.",
        key_facts=["app down", "data lost", "4 hours"],
        answer="P1 means the app is down or data has been lost. The fix target is within four hours of confirming the P1. [2][1]",
    )
    print(f"Judge model: {judge_model_name()}")
    print(result.model_dump_json(indent=2))
