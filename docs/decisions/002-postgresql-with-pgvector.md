# 002 – PostgreSQL with pgvector as the single database

- **Status:** Accepted

## Context

The system stores two kinds of data:

- **Structured data:** companies, documents, extracted values (field, period, value, page), analyst corrections, ratios, pipeline jobs and metrics. These are linked to each other (a value belongs to a document, which belongs to a company).
- **Searchable text:** passages from the notes, which the AI agent must find by meaning, not only by exact words. This needs vector search.

PDF files themselves are large and are kept in file storage. The database stores only their path.

## Decision

Use **PostgreSQL** with the **pgvector** extension for all structured data and for vector search.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| MongoDB | Flexible documents are not needed: the data has a stable shape and many relations. Vector search is mainly offered in its managed cloud service, which conflicts with running everything locally. |
| PostgreSQL + a separate vector database (Qdrant, Chroma) | Works, but adds a second database to run, back up and keep consistent, for a small volume of notes. |
| SQLite | Simple, but weak for concurrent writes from the API and the worker, and no pgvector. |

## Consequences

- One database to run, back up and inspect.
- Relations and constraints (for example, a correction must point to an existing value) are enforced by the database.
- The pipeline job queue can also live in PostgreSQL, avoiding a separate message broker.
- If note volume becomes very large, a dedicated vector database can be added later behind the `search_notes` tool without changing the agent.
