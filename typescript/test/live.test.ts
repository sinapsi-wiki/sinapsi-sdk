// Live tests. The first group makes a few read-only, unauthenticated calls to public wikis.
// The second group needs SINAPSI_TOKEN and SINAPSI_TEST_SPACE (a throwaway space with fake data).
import { test } from "node:test";
import assert from "node:assert/strict";
import { ConflictError, PageNotFoundError, Sinapsi } from "../src/index.js";

const live = process.env.SINAPSI_LIVE !== "0";

test("public catalogue and search", { skip: !live && "SINAPSI_LIVE=0" }, async () => {
  const c = new Sinapsi({ token: "" });
  const wikis = await c.listPublicWikis();
  assert.ok(wikis.some((w) => w.id === "geo"));
  const hits = await c.searchPublic("geo", "citations");
  assert.ok(hits.length > 0 && hits[0].slug);
});

test("public page and missing page", { skip: !live && "SINAPSI_LIVE=0" }, async () => {
  const c = new Sinapsi({ token: "" });
  assert.ok((await c.getPublicPage("geo", "overview")).body);
  await assert.rejects(c.getPublicPage("geo", "no-such-page-zzz"), PageNotFoundError);
});

const haveAccount = Boolean(process.env.SINAPSI_TOKEN && process.env.SINAPSI_TEST_SPACE);

test("two agents: conflict and updatePage", { skip: !haveAccount && "set SINAPSI_TOKEN and SINAPSI_TEST_SPACE (a throwaway space with fake data)" }, async () => {
  const space = process.env.SINAPSI_TEST_SPACE!;
  const slug = "sdk-test/" + Math.random().toString(16).slice(2, 10);
  const a = new Sinapsi({ space, agent: "sdk-test-a" });
  const b = new Sinapsi({ space, agent: "sdk-test-b" });
  const first = await a.writePage(slug, "SDK test page", "## Limit\n\nThe limit is 50 MB.");
  const seenByB = await b.getPage(slug);
  await a.updatePage(slug, (t) => t.replace("50", "25"));
  await assert.rejects(
    b.writePage(slug, "SDK test page", "## Limit\n\nThe limit is 75 MB.", { baseVersion: seenByB.version }),
    (e: any) => e instanceof ConflictError && Boolean(e.currentVersion) && Object.keys(e.changedSectionsNowSay).length > 0,
  );
  const r = await b.updatePage(slug, (t) => t.replace("25", "30"));
  assert.notEqual(r.version, first.version);
  assert.ok((await b.getPage(slug)).body.includes("30 MB"));
});
