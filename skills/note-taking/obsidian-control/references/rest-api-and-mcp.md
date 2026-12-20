# Local REST API with MCP: reference

Plugin 5.5.2 on Obsidian 1.15.0, verified live 2026-11-07. Full spec: `GET /openapi.json`.

- Base `https://127.0.0.1:<port>` (default 27124; the plain-HTTP port 27123 is off).
- TLS: verify against `crypto.caCert` from the plugin's `data.json`; hostname `127.0.0.1` verifies.
- Auth: `Authorization: Bearer <apiKey>`. `GET /` answers without auth (status, versions); with auth it adds `certificateInfo`, `apiExtensions`, `state`.
- Failed auth is throttled: ten wrong keys in a minute from one source give 429 until the minute ends.

## Endpoints

| Method and path | Purpose | Notes |
| --- | --- | --- |
| `GET /vault/`, `GET /vault/DIR/` | list | trailing slash for folders |
| `GET /vault/PATH` | read | `Accept: text/markdown` (ETag = version); `application/vnd.olrapi.note+json` (content, frontmatter, tags, links, backlinks, stat, `version`); `application/vnd.olrapi.document-map+json` (`version`, `headings` tree, `blocks`, `frontmatterFields`) |
| `PUT /vault/PATH` | create or overwrite | `If-None-Match: *` = create-only (412 if it exists); creates missing folders |
| `POST /vault/PATH` | append bytes to the end | verbatim, so add your own leading newline; `Reject-If-Content-Preexists: true` |
| `PATCH /vault/PATH` | structured edit | JSON instruction (below); returns the new content and ETag |
| `DELETE /vault/PATH[?permanent=true]` | delete | default goes to trash |
| `/active/` (GET, PUT, POST, PATCH, DELETE) | same operations on the focused note | the operator is in that note: read the path, avoid writes |
| `POST /open/PATH[?newLeaf=true]` | open in the UI | changes focus |
| `GET /commands/`, `POST /commands/ID/` | list or run commands | side effects |
| `POST /search/simple/?query=&contextLength=` | text search | filename, score, matches with context |
| `POST /search/` with `Content-Type: application/vnd.olrapi.jsonlogic+json` | metadata query | vars such as `frontmatter.status`, `path`, `tags`; extra ops `glob`, `regexp`. The Dataview DQL content type returns 400 in 5.5.2 |
| `GET /tags/` | tags with counts | |
| `POST /events/EMITTER/EVENT/` | Server-Sent Events subscription | returns a signed listener URL; could watch for edits |
| `/mcp/` | MCP Streamable HTTP | below |

## Versions and concurrency

- The version token is the ETag of PUT, POST and PATCH responses and of a `text/markdown` GET, for example `"e6478e"`. It equals `version` in the note and document-map JSON.
- Send `If-Match: "<version>"` on PUT, POST or PATCH, or `"ifMatch": "<version>"` inside a PATCH body. A stale version returns 412 ("If-Match named X, but the file is now at version Y") and nothing is written.
- JSON GETs carry an Express `W/"..."` ETag header. It is not a version.

## PATCH instruction (Markdown-Patch v2, the default)

`Content-Type: application/json`, body for example:

```json
{"targetType": "heading", "target": ["Title", "Section"], "operation": "append", "content": "text\n"}
```

- `targetType`: `heading`, `block` or `frontmatter`. `target`: heading path array (top level first), block id string, or frontmatter key.
- `operation`: `replace`, `prepend`, `append`, `delete`.
- `scope`: `content` (default), `marker`, `markerAndContent`, or `parent` (a heading move, with operation `replace` and `destination: {"parent": [...], "place": "first" | "last" | {"before": [...]} | {"after": [...]}}`).
- Payload: `content` (string) for headings and blocks, `value` (any JSON) for frontmatter.
- Options: `createTargetIfMissing`, `rejectIfContentPreexists` (409 on a duplicate), `ifMatch`, `within` (one top-level block of a section by index).
- Verified: heading append, frontmatter replace and create, stale `ifMatch` 412, duplicate 409, moving a section under another heading (heading level adjusted, text identical).

## MCP

- Revisions: `2026-07-28` (stateless, `_meta` envelope plus `Mcp-Method`/`Mcp-Name` headers) dropped the connection in testing. `2025-06-18` works: POST `initialize`, read the `Mcp-Session-Id` response header, POST `notifications/initialized` (202), send requests with the session header, `DELETE /mcp/` to close.
- Tools (20): vault_list, vault_read, vault_write, vault_read_binary, vault_append, vault_patch, vault_delete, vault_move, vault_copy, vault_get_document_map, active_file_get_path, search_query, search_simple, tag_list, command_list, command_execute, open_file, vault_get_download_url, vault_get_upload_url, events_get_listener_url.
- REST has no move, copy or binary read; MCP does. `vault_move` arguments: `path`, `destination` (ending in `/` keeps the name), `allowOverwrite`, `ifMatch`. It rewrote a backlink in testing.
- Registering this server natively in Hermes (`mcp_servers`) would load 20 tools into every session and store the key in Hermes config. That is an operator decision; it is not configured.
