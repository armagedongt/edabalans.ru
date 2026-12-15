import assert from "node:assert/strict";
import test from "node:test";

import { handleRequest } from "../src/index.mjs";

test("health is public and contains no Telegram details", async () => {
  const response = await handleRequest(new Request("https://relay.test/health"), {});
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { status: "ready" });
});

test("relay rejects requests without its shared secret", async () => {
  const missing = await handleRequest(
    new Request("https://relay.test/telegram/getMe", { method: "POST" }),
    { RELAY_TOKEN: "expected" },
  );
  const wrong = await handleRequest(
    new Request("https://relay.test/telegram/getMe", {
      method: "POST",
      headers: { "X-Edabalans-Relay-Token": "not-the-expected-secret" },
    }),
    { RELAY_TOKEN: "expected" },
  );
  assert.equal(missing.status, 401);
  assert.equal(wrong.status, 401);
});

test("relay strips private headers and forwards the body to Telegram", async () => {
  const calls = [];
  const request = new Request("https://relay.test/telegram/getUpdates", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Edabalans-Relay-Token": "relay-secret",
      "X-Telegram-Bot-Token": "123456:abcdefghijklmnopqrstuvwxyz",
      "X-Untrusted-Forwarded-Header": "must-not-reach-telegram",
    },
    body: JSON.stringify({ timeout: 25 }),
  });
  const response = await handleRequest(request, { RELAY_TOKEN: "relay-secret" }, async (url, options) => {
    calls.push({ url, options, body: await new Response(options.body).text() });
    return new Response(JSON.stringify({ ok: true, result: [] }), {
      headers: { "Content-Type": "application/json" },
    });
  });

  assert.equal(response.status, 200);
  assert.equal(calls[0].url, "https://api.telegram.org/bot123456:abcdefghijklmnopqrstuvwxyz/getUpdates");
  assert.equal(calls[0].options.method, "POST");
  assert.equal(calls[0].options.headers.has("X-Edabalans-Relay-Token"), false);
  assert.equal(calls[0].options.headers.has("X-Telegram-Bot-Token"), false);
  assert.equal(calls[0].options.headers.has("X-Untrusted-Forwarded-Header"), false);
  assert.equal(calls[0].body, JSON.stringify({ timeout: 25 }));
});

test("file relay requires authentication and streams bytes without caching", async () => {
  const url = "https://relay.test/telegram/file/videos/file_42.mp4";
  const env = { RELAY_TOKEN: "private" };
  const bot = "123456:abcdefghijklmnopqrstuvwxyz";
  assert.equal((await handleRequest(new Request(url), env)).status, 401);
  const headers = { "X-Edabalans-Relay-Token": "private", "X-Telegram-Bot-Token": bot };
  let fetched = 0;
  const fetcher = async (target, options) => {
    fetched++;
    assert.equal(target, `https://api.telegram.org/file/bot${bot}/videos/file_42.mp4`);
    assert.equal(options.redirect, "manual");
    assert.equal(options.headers, undefined);
    return new Response(Uint8Array.from([1, 2, 3]));
  };
  const ok = await handleRequest(new Request(url, { headers }), env, fetcher);
  assert.equal(ok.headers.get("Cache-Control"), "private, no-store");
  assert.deepEqual([...new Uint8Array(await ok.arrayBuffer())], [1, 2, 3]);
  const malformed = new Request("https://relay.test/telegram/file/videos/%2Fsecrets.mp4", { headers });
  assert.equal((await handleRequest(malformed, env, fetcher)).status, 400);
  assert.equal(fetched, 1);
});
