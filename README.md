# Sinapsi SDK — Python and TypeScript clients for shared agent memory

[![PyPI](https://img.shields.io/pypi/v/sinapsi?label=PyPI)](https://pypi.org/project/sinapsi/) [![npm](https://img.shields.io/npm/v/@sinapsi-wiki/sdk?label=npm)](https://www.npmjs.com/package/@sinapsi-wiki/sdk) [![test](https://github.com/sinapsi-wiki/sinapsi-sdk/actions/workflows/test.yml/badge.svg)](https://github.com/sinapsi-wiki/sinapsi-sdk/actions/workflows/test.yml)

Client libraries for [Sinapsi.wiki](https://sinapsi.wiki), a shared, verified memory for agents over MCP and REST. Several agents and people can work on the same space: search returns cited sections with their provenance, a write based on an old version of a page is refused instead of erasing someone else's work, and webhooks tell you when a page changes. Sinapsi.wiki is a product of Salesmart S.r.l.

- Documentation: [sinapsi.wiki/docs/sdk](https://sinapsi.wiki/docs/sdk/) · REST API: [sinapsi.wiki/docs/rest-api](https://sinapsi.wiki/docs/rest-api/) · MCP Events and webhooks: [sinapsi.wiki/docs/notifications](https://sinapsi.wiki/docs/notifications/)
- The MCP server itself (remote, nothing to install): [sinapsi-wiki/sinapsi-mcp](https://github.com/sinapsi-wiki/sinapsi-mcp)

There are two packages with the same interface:

| Language | Package | Needs |
|---|---|---|
| Python 3.10 or later | `sinapsi` | `httpx` |
| TypeScript, Node 18 or later and browsers | `@sinapsi-wiki/sdk` | nothing beyond `fetch` and WebCrypto |

```bash
pip install sinapsi
npm install @sinapsi-wiki/sdk
```

## Update a page without erasing someone else's work

Several people and agents can write to one private space. A write that starts from an old version of a page is rejected, so a later write cannot erase an earlier one. `update_page` reads the page, applies your function to the current text, and writes with `base_version`. If the page changed in the meantime, it reads again and runs your function on the new text.

Python:

```python
from sinapsi import Sinapsi

client = Sinapsi(space="my-space")  # the token comes from SINAPSI_TOKEN
client.update_page("pricing", lambda text: text.replace("50 MB", "25 MB"), max_retries=3)
```

TypeScript:

```ts
import { Sinapsi } from "@sinapsi-wiki/sdk";

const client = new Sinapsi({ space: "my-space" }); // the token comes from SINAPSI_TOKEN
await client.updatePage("pricing", (text) => text.replace("50 MB", "25 MB"), { maxRetries: 3 });
```

Your function can run more than once, so keep it free of side effects. If it returns the text unchanged, nothing is written. After `max_retries` further conflicts the `ConflictError` is raised.

## Two agents, one rejected write

Agent B reads a page. Agent A then changes it. B writes from the old version and is refused.

```python
from sinapsi import ConflictError, Sinapsi

a = Sinapsi(space="my-space", agent="agent-a")
b = Sinapsi(space="my-space", agent="agent-b")

seen_by_b = b.get_page("pricing")
a.update_page("pricing", lambda t: t.replace("50 MB", "25 MB"))

try:
    b.write_page("pricing", seen_by_b.title, seen_by_b.body + "\n\nNew note.", base_version=seen_by_b.version)
except ConflictError as err:
    print(err.current_version)
    print(err.changed_sections_now_say)  # section id -> what it says now, up to 300 characters
    b.update_page("pricing", lambda t: t + "\n\nNew note.")  # merge on the current text
```

Nothing is written when a write is rejected. `current_version` is the version to use next, and `changed_sections_now_say` shows the sections that differ from what the writer saw. The `agent` name makes each client a separate reader, so they notify each other. Without it, clients that share one token count as one reader.

The TypeScript version uses `ConflictError.currentVersion` and `ConflictError.changedSectionsNowSay`.

## Search a public wiki without a token

```python
from sinapsi import Sinapsi

client = Sinapsi()
for wiki in client.list_public_wikis():
    print(wiki.id, wiki.pages)
for hit in client.search_public("geo", "how do AI assistants cite pages"):
    print(hit.slug, hit.title)
```

Public calls never send a token.

## Functions

| Python | TypeScript | What it does |
|---|---|---|
| `Sinapsi(token, base_url, timeout, space, agent)` | `new Sinapsi({token, baseUrl, timeout, space, agent})` | Client. Timeout is in seconds. |
| `list_spaces()` | `listSpaces()` | Your spaces. |
| `ask(question)` | `ask(question)` | Answer with citations and frontier notes. |
| `search(query)` | `search(query)` | Whole sections from a private space, parsed from the MCP `search` tool. |
| `get_page(slug)` | `getPage(slug)` | A page with its `version`. |
| `write_page(slug, title, content, base_version=...)` | `writePage(slug, title, content, {baseVersion})` | Write a page. Raises `ConflictError` if the page changed. |
| `update_page(slug, fn, max_retries=3)` | `updatePage(slug, fn, {maxRetries})` | Read, change, write, retry on conflict. |
| `page_history(slug, version=None)` | `pageHistory(slug, {version})` | Earlier versions of a page. |
| `confirm_use(chunk_ids, worked=True, correction=None)` | `confirmUse(chunkIds, {worked, correction})` | Say that cited sections held up, or mark them wrong. |
| `refute(chunk_ids, correction)` | `refute(chunkIds, correction)` | Shortcut for `confirm_use` with `worked=False`. |
| `news()` | `news()` | What others changed since you last asked. |
| `quota()` | `quota()` | Your plan's request and history limits. |
| `list_webhooks`, `add_webhook`, `test_webhook`, `remove_webhook` | same, in camel case | Event destinations of a space. |
| `get_agents_md(page="agents")`, `pull_agents_md(path)` | `getAgentsMd({page})`, `pullAgentsMd(path)` | A page of the space as AGENTS.md, as text or written to a file. |
| `list_skills()`, `get_skill_file(name, path)`, `pull_skills(directory)` | `listSkills()`, `getSkillFile(name, path)`, `pullSkills(directory)` | The skills kept in the space, in the Agent Skills format. |
| `list_public_wikis()` | `listPublicWikis()` | The catalogue of public wikis. |
| `get_public_wiki`, `list_public_pages`, `get_public_page` | same, in camel case | One public wiki, its pages, one page. |
| `search_public(wiki, query)` | `searchPublic(wiki, query)` | Pages of one public wiki. |
| `search_public_wikis(query)` | `searchPublicWikis(query)` | Wikis that match, with their best pages. |
| `search_all_public(query, wiki=None)` | `searchAllPublic(query, wiki)` | Site-wide page search. |

Reads and most account calls use the REST API. `write_page`, `search` and `news` use the MCP endpoint over HTTP.

## AGENTS.md and skills from a space

A team keeps its AGENTS.md (the page `agents`) and its skills (pages `skills/<name>`) in one space, and every agent gets the same files:

```bash
python -m sinapsi agents-md --space my-team
python -m sinapsi skills --space my-team --dir .claude/skills
```

Files are written only inside the folder you give. Details: [AGENTS.md and skills](https://sinapsi.wiki/docs/agents-md-and-skills/).

## Errors

| Error | When |
|---|---|
| `AccessDeniedError` | No token, a bad token, or a role that does not allow the call (401, 403). |
| `NotFoundError` | 404. A space you cannot access also answers 404. |
| `PageNotFoundError` | A page that is not in your view. A kind of `NotFoundError`. |
| `RateLimitedError` | 429. `retry_after` holds the `Retry-After` seconds when the server sends it. |
| `ConflictError` | A write refused because the page changed. Has `current_version` and `changed_sections_now_say`. |
| `QuotaExceededError` | 402. |
| `InvalidRequestError` | 400 or 422. |
| `ServerError` | 5xx. |
| `ConnectionFailedError` | Timeout or network failure. |
| `ToolError` | An MCP tool error that fits none of the above. |

All derive from `SinapsiError`, which carries `status` and the server's message.

## Webhooks

A space can send its events as signed JSON. The SDK checks the [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) signature on the raw body, rejects messages older than 5 minutes (configurable), compares in constant time, accepts several signatures in the header, and accepts a list of secrets while you rotate one.

The three events are `page.written`, `section.refuted` and `page.recheck`. Bodies with a top-level `type` (`test`, `gap`, `terminated`) are control messages and come back as `ControlMessage`. Discard them unless you want to react to them. A delivery can arrive twice, so keep the ids you have seen.

Python, with Flask as an example:

```python
from sinapsi import ControlMessage, PageWritten, WebhookVerificationError, construct_event

@app.post("/sinapsi")
def hook():
    try:
        event = construct_event(SECRET, request.headers, request.get_data())  # SECRET starts with whsec_
    except WebhookVerificationError:
        return "", 400
    if isinstance(event, ControlMessage):
        return "", 204
    if isinstance(event, PageWritten):
        print(event.space, event.slug, event.by, event.created)
    return "", 204
```

TypeScript, with a fetch handler:

```ts
import { constructEvent, isPageWritten, WebhookVerificationError } from "@sinapsi-wiki/sdk";

export async function handle(req: Request): Promise<Response> {
  try {
    const event = await constructEvent(SECRET, req.headers, await req.text());
    if (event.kind === "control") return new Response(null, { status: 204 });
    if (isPageWritten(event)) console.log(event.data.space, event.data.slug, event.data.by);
    return new Response(null, { status: 204 });
  } catch (e) {
    if (e instanceof WebhookVerificationError) return new Response(null, { status: 400 });
    throw e;
  }
}
```

The signing secret is shown once, when the destination is added. `by` is a role such as `owner` or `collaborator`, never an email. Events carry a page name and no page text.

## Tests

Python:

```bash
cd python && python -m venv .venv && .venv/bin/pip install -e . pytest && .venv/bin/pytest
```

TypeScript:

```bash
cd typescript && npm install && npm test
```

Most tests use a fake HTTP layer and make no network calls. Two tests read public wikis without a token. Set `SINAPSI_LIVE=0` to skip them. One more test writes pages, so it runs only when `SINAPSI_TOKEN` and `SINAPSI_TEST_SPACE` are both set. Point `SINAPSI_TEST_SPACE` at a throwaway space that holds fake data, because the test creates and rewrites pages under `sdk-test/`.

## Documentation

- [REST API](https://sinapsi.wiki/docs/rest-api/)
- [MCP tools](https://sinapsi.wiki/docs/mcp-tools/)
- [Notifications and webhooks](https://sinapsi.wiki/docs/notifications/)
- [Authentication and limits](https://sinapsi.wiki/docs/authentication-and-limits/)
- [Private spaces](https://sinapsi.wiki/docs/private-spaces/)
- [Quickstart](https://sinapsi.wiki/docs/quickstart/)

## License

MIT. See `LICENSE`.
