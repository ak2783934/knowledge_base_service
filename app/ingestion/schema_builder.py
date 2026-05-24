from typing import Any, Optional

from pydantic import BaseModel, Field, create_model

from app.db.models.schema_models import EntityType

# Maps schema field_type strings → Python types for dynamic Pydantic model creation
FIELD_TYPE_MAP: dict[str, type] = {
    "string": str,
    "text": str,
    "integer": int,
    "float": float,
    "boolean": bool,
    "date": str,       # keep as string; LLM returns ISO format, parse on storage
    "datetime": str,
    "url": str,
    "email": str,
}


def build_extraction_model(entity_type: EntityType) -> type[BaseModel]:
    """
    Builds a dynamic Pydantic model from an EntityType's FieldDefinitions.

    The Field(description=...) carries the NL description from the schema
    directly into the model — LlamaIndex passes this to the LLM so it knows
    exactly what each field means, not just its name and type.
    """
    fields: dict[str, Any] = {}
    for field_def in entity_type.field_definitions:
        python_type = FIELD_TYPE_MAP.get(field_def.field_type, str)
        if field_def.is_required:
            fields[field_def.name] = (
                python_type,
                Field(..., description=field_def.description),
            )
        else:
            fields[field_def.name] = (
                Optional[python_type],
                Field(default=None, description=field_def.description),
            )

    return create_model(f"{entity_type.name}Extraction", **fields)


def build_list_model(item_model: type[BaseModel]) -> type[BaseModel]:
    """Wraps an extraction model in a list container for batch extraction."""
    return create_model(
        f"{item_model.__name__}List",
        items=(
            list[item_model],
            Field(default_factory=list, description="All extracted entities. Empty list if none found."),
        ),
    )


def build_extraction_prompt(entity_type: EntityType, parent_context: str = "") -> str:
    """
    Builds the LLM prompt template for a given entity type.
    Field descriptions are inlined so the LLM understands extraction intent.
    The {text_chunk} placeholder is filled by LlamaIndex at call time.
    """
    field_lines = []
    for f in entity_type.field_definitions:
        req_label = "REQUIRED" if f.is_required else "optional"
        field_lines.append(f"  - {f.name} ({f.field_type}, {req_label}): {f.description}")

    context_block = f"\nContext about the source: {parent_context}\n" if parent_context else ""

    return (
        f"You are a precise information extractor. "
        f"Extract every '{entity_type.name}' entity from the document text below.\n\n"
        f"What a '{entity_type.name}' is: {entity_type.description}\n"
        f"{context_block}\n"
        f"Fields to extract:\n" + "\n".join(field_lines) + "\n\n"
        "Rules:\n"
        "- Only extract information explicitly stated in the text. Never infer or hallucinate.\n"
        "- If a required field is not present, set it to null.\n"
        "- Return an empty list if no entities of this type are found.\n"
        "- If the same entity appears multiple times, return it only once.\n\n"
        "Document text:\n"
        "{text_chunk}"
    )
