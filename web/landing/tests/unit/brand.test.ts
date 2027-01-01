import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const src = path.join(__dirname, "../../src");

function files(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? files(path.join(dir, e.name)) : [path.join(dir, e.name)],
  );
}

describe("brand", () => {
  it("names the product NoticeNav, never the old name, anywhere in the page code", () => {
    const old = /notice[ _-]?wise/i;
    const hits = files(src)
      .filter((f) => /\.(tsx?|css|svg)$/.test(f))
      .flatMap((f) =>
        readFileSync(f, "utf8")
          .split("\n")
          // The in-memory store's global key is internal and never shown.
          .filter((line) => old.test(line.replaceAll("__noticewiseStore", "")))
          .map((line) => `${path.relative(src, f)}: ${line.trim()}`),
      );
    expect(hits).toEqual([]);
  });
});
