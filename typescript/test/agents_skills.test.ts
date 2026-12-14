import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile, access } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { PageNotFoundError } from "../src/index.js";
import { jsonResponse, makeClient } from "./helpers.js";

const AGENTS = "<!-- From Sinapsi: space t, page agents, version v1. -->\n\n# Rules\n\nRun the tests.\n";
const SKILLS = { skills: [
  { name: "deploy", description: "Deploy to staging", version: "v2", page: "skills/deploy", files: ["SKILL.md", "references/checklist.md"] },
  { name: "../evil", description: "x", version: "v", page: "x", files: ["SKILL.md"] },
  { name: "tricky", description: "x", version: "v", page: "x", files: ["SKILL.md", "../../outside.md"] },
] };

const handler = (url: URL) => {
  const p = url.pathname;
  if (p === "/api/v1/spaces/t/agents-md") {
    if (url.searchParams.get("page") === "missing") return jsonResponse({ detail: "pagina inesistente: missing" }, 404);
    return new Response(AGENTS, { headers: { "content-type": "text/markdown" } });
  }
  if (p === "/api/v1/spaces/t/skills") return jsonResponse(SKILLS);
  if (p.startsWith("/api/v1/spaces/t/skills/")) return new Response(`file ${p.split("/skills/")[1]}/${url.searchParams.get("file")}\n`);
  return jsonResponse({ detail: p }, 500);
};

test("getAgentsMd and pullAgentsMd", async () => {
  const c = makeClient(handler, { space: "t" });
  assert.equal(await c.getAgentsMd(), AGENTS);
  const dir = await mkdtemp(join(tmpdir(), "sinapsi-"));
  await c.pullAgentsMd(join(dir, "AGENTS.md"));
  assert.equal(await readFile(join(dir, "AGENTS.md"), "utf8"), AGENTS);
});

test("a missing page is PageNotFoundError", async () => {
  await assert.rejects(makeClient(handler, { space: "t" }).getAgentsMd({ page: "missing" }), PageNotFoundError);
});

test("pullSkills writes only inside the folder", async () => {
  const dir = await mkdtemp(join(tmpdir(), "sinapsi-"));
  const written = await makeClient(handler, { space: "t" }).pullSkills(join(dir, "skills"));
  assert.deepEqual(written.map((w) => relative(join(dir, "skills"), w)).sort(),
    ["deploy/SKILL.md", "deploy/references/checklist.md", "tricky/SKILL.md"]);
  assert.equal(await readFile(join(dir, "skills", "deploy", "SKILL.md"), "utf8"), "file deploy/SKILL.md\n");
  await assert.rejects(access(join(dir, "outside.md")));
});
