import logging
from dataclasses import dataclass

from llama_index.core import PromptTemplate
from llama_index.core.llms import LLM

from app.db.models.schema_models import EntityType
from app.ingestion.schema_builder import (
    build_extraction_model,
    build_extraction_prompt,
    build_list_model,
)

logger = logging.getLogger(__name__)

# Pages processed together in a single LLM call.
# Overlap ensures entities that span a page boundary are captured in at least one window.
PAGE_WINDOW_SIZE = 5
PAGE_WINDOW_OVERLAP = 1


@dataclass
class ExtractionResult:
    entity_type_name: str
    data: dict
    page_start: int
    page_end: int


class EntityExtractor:
    """
    Extracts structured entities from page text using an LLM.

    Uses windowed processing: pages are grouped into overlapping windows
    so no entity is silently dropped at a page boundary, and context
    windows stay within the LLM's token limit.
    """

    def __init__(self, llm: LLM):
        self.llm = llm

    def extract_from_pages(
        self,
        pages: list[tuple[int, str]],  # (page_number, text)
        entity_type: EntityType,
        parent_context: str = "",
    ) -> list[ExtractionResult]:
        extraction_model = build_extraction_model(entity_type)
        list_model = build_list_model(extraction_model)
        prompt_str = build_extraction_prompt(entity_type, parent_context)
        prompt = PromptTemplate(prompt_str)

        results: list[ExtractionResult] = []

        for window in self._windows(pages):
            page_nums = [num for num, _ in window]
            combined_text = "\n\n---\n\n".join(
                f"[Page {num}]\n{text}" for num, text in window
            )

            try:
                output = self.llm.structured_predict(
                    output_cls=list_model,
                    prompt=prompt,
                    text_chunk=combined_text,
                )
                for item in output.items:
                    results.append(
                        ExtractionResult(
                            entity_type_name=entity_type.name,
                            data=item.model_dump(exclude_none=True),
                            page_start=min(page_nums),
                            page_end=max(page_nums),
                        )
                    )
            except Exception:
                logger.warning(
                    "Extraction failed for '%s' on pages %d–%d",
                    entity_type.name,
                    min(page_nums),
                    max(page_nums),
                    exc_info=True,
                )

        logger.debug(
            "Extracted %d '%s' entities from %d pages",
            len(results),
            entity_type.name,
            len(pages),
        )
        return results

    @staticmethod
    def _windows(
        pages: list[tuple[int, str]],
    ) -> list[list[tuple[int, str]]]:
        """Splits pages into overlapping windows."""
        if not pages:
            return []
        step = max(1, PAGE_WINDOW_SIZE - PAGE_WINDOW_OVERLAP)
        return [pages[i : i + PAGE_WINDOW_SIZE] for i in range(0, len(pages), step)]
