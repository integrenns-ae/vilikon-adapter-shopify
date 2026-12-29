"""Check every document of queries.py against Shopify's published schema and write the part of it that is used.

    python tools/schema.py            check only
    python tools/schema.py --write    also refresh tests/schema.graphql, which the stand-in store of the tests runs on

The schema needs no login: Shopify serves it for its own API explorer. Run this before raising API_VERSION.
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
from graphql import (
    GraphQLInputObjectType,
    GraphQLObjectType,
    GraphQLScalarType,
    GraphQLSchema,
    GraphQLUnionType,
    TypeInfo,
    TypeInfoVisitor,
    Visitor,
    build_client_schema,
    get_introspection_query,
    get_named_type,
    parse,
    print_schema,
    validate,
    visit,
)
from graphql.utilities import lexicographic_sort_schema

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shopify_adapter.config import API_VERSION  # noqa: E402
from shopify_adapter.queries import DOCUMENTS  # noqa: E402

URL = f"https://shopify.dev/admin-graphql-direct-proxy/{API_VERSION}"


def fetch() -> GraphQLSchema:
    query = get_introspection_query(descriptions=False, directive_is_repeatable=False)
    r = httpx.post(URL, json={"query": query}, timeout=90)
    r.raise_for_status()
    return build_client_schema(r.json()["data"], assume_valid=True)


def problems(schema: GraphQLSchema) -> list[str]:
    out = []
    for name, text in DOCUMENTS.items():
        document = parse(text)
        out += [f"{name}: {e.message}" for e in validate(schema, document)]
        info = TypeInfo(schema)

        class Deprecated(Visitor):
            def enter_field(self, node, *_, info=info, name=name, out=out):
                field = info.get_field_def()
                if field is not None and field.deprecation_reason:
                    out.append(f"{name}: {node.name.value} is deprecated: {field.deprecation_reason}")

        visit(document, TypeInfoVisitor(info, Deprecated()))
    return out


def used(schema: GraphQLSchema) -> GraphQLSchema:
    """The schema reduced to the fields the documents ask for, with their arguments and every type those need."""
    fields: dict[str, set[str]] = {}
    keep: set[str] = set()

    def note(t) -> None:
        named = get_named_type(t)
        if named is None or named.name in keep:
            return
        keep.add(named.name)
        if isinstance(named, GraphQLInputObjectType):
            for f in named.fields.values():
                note(f.type)
        if isinstance(named, GraphQLUnionType):
            for member in named.types:
                note(member)

    for text in DOCUMENTS.values():
        info = TypeInfo(schema)

        class Collect(Visitor):
            def enter_field(self, node, *_, info=info):
                field, parent = info.get_field_def(), info.get_parent_type()
                if field is None or parent is None or node.name.value == "__typename":
                    return
                fields.setdefault(parent.name, set()).add(node.name.value)
                note(parent)
                note(field.type)
                for a in field.args.values():
                    note(a.type)

        visit(parse(text), TypeInfoVisitor(info, Collect()))
    for name in keep:
        t = schema.type_map[name]
        if isinstance(t, GraphQLObjectType):
            t.interfaces = []
            plain = [
                k for k, f in t.fields.items() if isinstance(get_named_type(f.type), GraphQLScalarType) and not f.args
            ]
            wanted = fields.get(name) or {"id" if "id" in t.fields else plain[0]}
            t.fields = {k: v for k, v in t.fields.items() if k in wanted}
    return GraphQLSchema(
        query=schema.query_type,
        mutation=schema.mutation_type,
        directives=schema.directives,
        types=[schema.type_map[n] for n in keep],
    )


def main() -> None:
    schema = fetch()
    found = problems(schema)
    print("\n".join(found) or f"{len(DOCUMENTS)} documents fit the schema {API_VERSION}")
    if found:
        sys.exit(1)
    if "--write" in sys.argv:
        text = print_schema(lexicographic_sort_schema(used(schema)))
        (ROOT / "tests" / "schema.graphql").write_text(text + "\n", encoding="utf-8")
        print(f"tests/schema.graphql: {len(text.splitlines())} lines")


if __name__ == "__main__":
    main()
