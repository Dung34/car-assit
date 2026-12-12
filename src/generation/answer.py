"""Một lượt hỏi đáp: context → prompt → LLM → Answer có citation (DATA-CONTRACT mục 5)."""

from __future__ import annotations

import time
from collections.abc import Mapping

from src.domain.citations import Answer, Usage
from src.domain.documents import RetrievedChunk
from src.domain.ports import LLMClient
from src.generation.citation import NO_EVIDENCE, parse_answer
from src.generation.prompts import format_context


def answer_question(
    question: str,
    context: list[RetrievedChunk],
    *,
    llm: LLMClient,
    template: str,
    prompt_version: str,
    documents: Mapping[str, Mapping],
    max_context_chunks: int,
) -> Answer:
    """Trả lời từ tối đa `max_context_chunks` chunk đầu của `context` (theo rank retrieval).

    Context rỗng → `abstain` ngay, không gọi LLM. Lỗi LLM để `LLMError` nổi lên cho caller.
    """
    start = time.perf_counter()
    context = context[:max_context_chunks]
    if not context:
        return Answer(
            question=question,
            answer=NO_EVIDENCE,
            behavior="abstain",
            llm_model=llm.model,
            prompt_version=prompt_version,
            latency_ms=0,
        )

    prompt = template.format(context=format_context(context), question=question)
    resp = llm.complete(prompt)
    behavior, answer, citations = parse_answer(resp.text, context, documents)
    return Answer(
        question=question,
        answer=answer,
        behavior=behavior,
        citations=citations,
        context=context,
        llm_model=resp.model,
        prompt_version=prompt_version,
        usage=Usage(input_tokens=resp.input_tokens, output_tokens=resp.output_tokens),
        latency_ms=int((time.perf_counter() - start) * 1000),
    )
