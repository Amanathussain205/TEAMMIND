"""Settings loaded from .env (API keys, model names, storage paths)."""

from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

# Put every .env value (including LANGSMITH_*) into the process environment, so
# libraries like LangSmith see them too. .env wins over stale terminal values.
load_dotenv(ENV_FILE, override=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    openai_api_key: str
    llm_model: str
    # How long the model thinks before it answers or reranks: "none", "low", "medium", "high", or empty
    # for the model's own choice (needed for models without this setting). Low keeps the quality and
    # saves about a second per question (DECISIONS.md, 2026-12-26).
    llm_effort: str = "low"
    embedding_model: str = "text-embedding-3-small"
    # Eval LLM judge (eval/judge.py). judge_provider "openai" uses openai_api_key;
    # "openrouter" uses openrouter_api_key and OpenRouter model IDs (e.g. anthropic/claude-sonnet-5.5).
    # judge_model is for development runs (empty means: use llm_model); final_judge_model is used
    # by `python -m eval.run_eval --final` for the results reported in the thesis.
    judge_provider: str = "openai"
    judge_model: str | None = None
    final_judge_model: str | None = None
    openrouter_api_key: str | None = None
    # Lock: any Opus model is refused unless this is true. Opus is reserved for the final
    # evaluation (April/May 2027); set ALLOW_OPUS=true in .env only then.
    allow_opus: bool = False
    # Judge calls per minute. New OpenRouter accounts are limited to 20 requests per minute per model.
    judge_rpm: int = 18

    jwt_secret: str
    jwt_expire_minutes: int = 480
    # Starting password of the demo users (app/core/seed.py). Not for real accounts.
    demo_password: str = "teammind-demo"

    chroma_dir: str = "storage/chroma"

    # PostgreSQL (app/core/database.py). Separate values, so a password may contain any character.
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "teammind"
    db_user: str = "teammind"
    db_password: str = ""
    # "require" for a database on the internet, so the connection is always encrypted.
    db_sslmode: str = "prefer"

    # What a search result is (app/retrieval/retriever.py): "document" returns the whole
    # document behind each matching chunk (parent-document retrieval), "chunk" the chunk itself.
    retrieval_parent: str = "document"
    # Hybrid search: BM25 keyword search next to vector search, merged by reciprocal rank fusion.
    retrieval_hybrid: bool = True
    # Reranking: the LLM orders the best search hits by relevance (one extra LLM call per question).
    retrieval_rerank: bool = True

    # Team style: the team's approved profile is added to the answering prompt (app/profiles/prompt.py).
    # Off until the evaluation shows that it helps.
    profile_in_prompt: bool = False

    # Voice questions (app/rag/voice.py). The older OpenAI transcription models stop on 2027-02-26.
    transcribe_model: str = "gpt-transcribe"

    # The public site: only accounts people created themselves can log in, each in a private space that
    # starts empty (app/core/accounts.py). The demo company does not exist there: its people are refused
    # and the retriever will not open its documents.
    demo_login: bool = False
    # Paid questions per day: for one person, one organization, one network address and the whole site.
    # They count for those accounts only.
    limit_person: int = 25
    limit_space: int = 60
    limit_address: int = 60
    limit_site: int = 100

    # For those accounts; used only with demo_login.
    # The site's own address: Google sends people back to it, and https makes the cookies secure.
    public_url: str = "http://127.0.0.1:8000"
    google_client_id: str = ""
    google_client_secret: str = ""
    # The Gmail account that sends the codes, with an app password (not the normal password).
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""

    corpus_dir: str = "data/corpus"
    manifest_path: str = "data/corpus/manifest.csv"
    # "Today" for the assistant (YYYY-MM-DD). The fictional corpus is set in early 2027, so the
    # default is the date of its newest current document; without it, date questions ("is this
    # overdue?") are answered from the real calendar. Empty means the real date.
    reference_date: str = "2027-03-03"

    @property
    def site_url(self) -> str:
        return self.public_url.rstrip("/")

    @property
    def is_local(self) -> bool:
        return urlsplit(self.public_url).hostname in ("127.0.0.1", "localhost")


settings = Settings() # type: ignore


def reference_date() -> date:
    """The assistant's "today": REFERENCE_DATE for the demo company, otherwise the real date."""
    if settings.demo_login or not settings.reference_date:
        return date.today()
    return date.fromisoformat(settings.reference_date)


def workplace() -> str:
    """How a prompt names the company. Accounts on the public site have not told us theirs."""
    return "" if settings.demo_login else " at Nimbleleaf Software"
