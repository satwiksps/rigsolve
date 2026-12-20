import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const { version } = JSON.parse(readFileSync("package.json", "utf8"));
const html = readFileSync(".next/server/app/index.html", "utf8");

test("the built homepage publishes the package version in JSON-LD", () => {
  const schema = html.match(
    /<script\b[^>]*type="application\/ld\+json"[^>]*>(.*?)<\/script>/s,
  );
  assert.ok(schema, "missing software metadata");
  assert.equal(JSON.parse(schema[1]).softwareVersion, version);
});

test("the installation instructions and footer show the release tag", () => {
  const text = html.replaceAll(/<!--.*?-->/gs, "");
  const instructions = text.match(
    /<section\b[^>]*id="get-started"[^>]*>(.*?)<\/section>/s,
  );
  const footer = text.match(/<footer\b[^>]*>(.*?)<\/footer>/s);
  assert.equal(instructions?.[1].match(/\bv(\d+\.\d+\.\d+)\b/)?.[1], version);
  assert.equal(footer?.[1].match(/\bv(\d+\.\d+\.\d+)\b/)?.[1], version);
});
