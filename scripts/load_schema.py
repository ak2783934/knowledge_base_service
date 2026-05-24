#!/usr/bin/env python3
"""Load a domain schema JSON file into PostgreSQL."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import get_settings
from app.schemas.schema_definition import DomainSchemaDefinition
from app.services.schema_service import SchemaService


def main() -> None:
    parser = argparse.ArgumentParser(description="Load a domain schema into the Knowledge Base")
    parser.add_argument("schema_file", type=Path, help="Path to JSON schema file")
    parser.add_argument("--dry-run", action="store_true", help="Validate without writing to DB")
    args = parser.parse_args()

    if not args.schema_file.exists():
        print(f"ERROR: File not found — {args.schema_file}", file=sys.stderr)
        sys.exit(1)

    raw = json.loads(args.schema_file.read_text())

    if args.dry_run:
        definition = DomainSchemaDefinition.model_validate(raw)
        print(f"✓ Schema valid: {definition.domain} v{definition.version}")
        print(f"  Entity types : {[et.name for et in definition.entity_types]}")
        print(f"  Relationships: {len(definition.relationships)}")
        return

    settings = get_settings()
    engine = create_engine(settings.postgres_dsn_sync)

    with Session(engine) as session:
        service = SchemaService(session)
        sv = service.load_from_file(args.schema_file)
        print(f"✓ Loaded: {sv.domain.name} v{sv.version} (id={sv.id})")
        print(f"  Status: {'active' if sv.is_active else 'inactive'}")
        print()
        print("  Entity hierarchy:")
        _print_hierarchy(service.get_entity_hierarchy(sv.domain.name))


def _print_hierarchy(nodes: list[dict], depth: int = 0) -> None:
    prefix = "  " * depth + ("└─ " if depth else "")
    for node in nodes:
        field_count = len(node["fields"])
        identifiers = [f["name"] for f in node["fields"] if f["is_identifier"]]
        id_hint = f"  [id: {', '.join(identifiers)}]" if identifiers else ""
        print(f"  {prefix}{node['name']} ({field_count} fields){id_hint}")
        _print_hierarchy(node.get("children", []), depth + 1)


if __name__ == "__main__":
    main()
