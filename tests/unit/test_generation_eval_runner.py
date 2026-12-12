import shutil
from pathlib import Path

from scripts.run_generation_eval import RecordingLLM, code_fingerprints
from src.domain.documents import RetrievedChunk
from src.domain.ports import LLMResponse
from src.generation.answer import answer_question
from src.retrieval.runfile import load_chunks


def test_fingerprints_are_independent_of_checkout_location(tmp_path):
    app = Path(__file__).resolve().parents[2]
    copied = tmp_path / "different-checkout"
    (copied / "scripts").mkdir(parents=True)
    shutil.copy(app / "scripts/run_generation_eval.py", copied / "scripts")
    shutil.copytree(app / "src/generation", copied / "src/generation")
    assert code_fingerprints(app) == code_fingerprints(copied)
    assert all(not Path(key).is_absolute() for key in code_fingerprints(app))


def test_record_raw_prefix_before_generation_parser():
    class FakeLLM:
        model = "fixture"

        def complete(self, prompt, *, temperature=0.0, max_tokens=1024):
            return LLMResponse(text="ABSTAIN: Example [1]", model=self.model)

    app = Path(__file__).resolve().parents[2]
    chunk = load_chunks(app / "tests/fixtures/contract/chunks.jsonl")[0]
    llm = RecordingLLM(FakeLLM())
    answer = answer_question(
        "Synthetic",
        [RetrievedChunk(chunk=chunk, rank=1, score=1, method="bm25")],
        llm=llm,
        template="{context}\n{question}",
        prompt_version="fixture",
        documents={},
        max_context_chunks=5,
    )
    assert llm.raw_text == "ABSTAIN: Example [1]"
    assert answer.answer == "Example [1]"
    assert answer.behavior == "abstain"
