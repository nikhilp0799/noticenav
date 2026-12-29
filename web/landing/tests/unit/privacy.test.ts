/**
 * Request bodies never reach logs or error reports (README Step 7, the letter rule).
 *
 * Every POST route gets a body with run-time canaries in each field it accepts, and then
 * every way it can fail: the save or count throws an error whose message and cause quote
 * the canary (as a database error quotes the value it refused), the cap check throws, the
 * database is missing, the body is not JSON, too large, or invalid. The test fails if a
 * canary shows up in anything written to the console or to stdout and stderr, or in the
 * reply, which a browser's error tracker would see. The Python side has the same test for
 * letter content: tests/test_letter_privacy.py.
 */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { format } from "node:util";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { POST as postClick } from "@/app/api/click/route";
import { POST as postContact } from "@/app/api/contact/route";
import { POST as postEarlyAccess } from "@/app/api/early-access/route";
import { POST as postNextStep } from "@/app/api/next-step/route";
import { POST as postSurvey } from "@/app/api/survey/route";
import { MAX_BODY_CHARS } from "@/lib/intake";
import { describeError } from "@/lib/log-safe";
import { handle } from "@/lib/proxy-handler";
import { setStore, type PgStore } from "@/lib/store";
import { NextRequest } from "next/server";
import { freshStore } from "./db";

/** A canary made at run time: lowercase letters only, so no code or number matches it. */
function canary(): string {
  const letters = "abcdefghijklmnopqrstuvwxyz";
  let out = "zq";
  for (let i = 0; i < 14; i++) out += letters[Math.floor(Math.random() * letters.length)];
  return out;
}

/** Everything the code under test writes where a log or an error report would see it. */
function capture(): () => string {
  const seen: string[] = [];
  for (const method of ["log", "info", "warn", "error", "debug", "trace"] as const) {
    vi.spyOn(console, method).mockImplementation((...args: unknown[]) => {
      seen.push(format(...args)); // an Error argument is written with its message and stack
    });
  }
  for (const stream of [process.stdout, process.stderr]) {
    vi.spyOn(stream, "write").mockImplementation(((chunk: unknown) => {
      seen.push(String(chunk));
      return true;
    }) as never);
  }
  return () => seen.join("\n");
}

function expectClean(text: string, canaries: string[]) {
  const leaked = canaries.filter((c) => text.includes(c));
  expect(leaked, "request content reached a log or error report").toEqual([]);
}

let ip = 0;
function post(url: string, body: unknown): Request {
  return new Request(`http://localhost${url}`, {
    method: "POST",
    headers: { "content-type": "application/json", "x-forwarded-for": `203.0.113.${++ip % 250}` },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

type Route = {
  name: string;
  url: string;
  handler: (r: Request) => Promise<Response>;
  /** A valid body with canaries in every free-text field it has. */
  body: (c: string[]) => Record<string, unknown>;
  write: keyof PgStore;
  limit: number;
};

const ROUTES: Route[] = [
  {
    name: "survey",
    url: "/api/survey",
    handler: postSurvey,
    body: (c) => ({
      q1: ["benefits"],
      q2: ["missed_deadline"],
      q3: "yes",
      q4: "pay_per_use",
      worst: `The letter said ${c[0]} and I missed it`,
      email: `${c[1]}@example.org`,
      palette: "periwinkle_sand",
      themeOverride: false,
      utm: { source: "flyer", medium: "print", campaign: "library" },
      website: "",
      elapsedMs: 15_000,
    }),
    write: "saveSurvey",
    limit: MAX_BODY_CHARS,
  },
  {
    name: "contact",
    url: "/api/contact",
    handler: postContact,
    body: (c) => ({
      kind: "press",
      message: `My renewal notice says ${c[0]}. What does it mean?`,
      name: `Jo ${c[1]}`,
      email: `${c[2]}@news.example`,
      organization: `https://${c[3]}.example`,
      website: "",
      elapsedMs: 30_000,
    }),
    write: "saveContact",
    limit: MAX_BODY_CHARS,
  },
  {
    name: "early access",
    url: "/api/early-access",
    handler: postEarlyAccess,
    body: (c) => ({ email: `${c[0]}@example.org`, website: "", elapsedMs: 20_000 }),
    write: "saveEarlyAccess",
    limit: MAX_BODY_CHARS,
  },
  {
    name: "click",
    url: "/api/click",
    handler: postClick,
    body: () => ({ target: "offer_case_pass", review: false, version: 2 }),
    write: "countClick",
    limit: 200,
  },
  {
    name: "next step",
    url: "/api/next-step",
    handler: postNextStep,
    body: () => ({ answer: "check_reply", review: false }),
    write: "countNextStep",
    limit: 200,
  },
];

let store: PgStore;
let seen: () => string;
let c: [string, string, string, string];
beforeEach(async () => {
  store = await freshStore();
  c = [canary(), canary(), canary(), canary()];
});
afterEach(() => {
  vi.restoreAllMocks();
  setStore(undefined);
});

/** An error as a database driver might throw it: the refused value in the message and cause. */
function quoting(value: string): Error {
  return new Error(`invalid input syntax for type text: "${value}"`, { cause: new Error(value) });
}

describe.each(ROUTES)("POST $url: nothing from the body is logged or echoed", (route) => {
  async function send(body: unknown, status: number) {
    seen = capture();
    const res = await route.handler(post(route.url, body));
    const reply = await res.text();
    expect(res.status).toBe(status);
    expectClean(seen(), c);
    expectClean(reply, c);
  }

  it("when it is saved", async () => {
    await send(route.body(c), 200);
  });

  it("when the save throws an error that quotes the request", async () => {
    vi.spyOn(store, route.write).mockRejectedValue(quoting(c[0]));
    await send(route.body(c), 500);
    expect(seen()).toMatch(/failed: Error/); // the failure itself is still logged
  });

  it("when the cap check throws an error that quotes the request", async () => {
    vi.spyOn(store, "recent").mockRejectedValue(quoting(c[0]));
    await send(route.body(c), 500);
  });

  it("when there is no database", async () => {
    setStore(null);
    await send(route.body(c), 503);
  });

  it("when the body is not JSON", async () => {
    await send(`{"email": "${c[0]}@example.org", "message": "${c[1]}`, 400);
  });

  it("when the body is too large", async () => {
    await send({ ...route.body(c), padding: `${c[0]} `.repeat(route.limit / 10) }, 413);
  });

  it("when every field is invalid", async () => {
    const body = Object.fromEntries(Object.keys(route.body(c)).map((k, i) => [k, c[i % 4]]));
    await send({ ...body, website: "", elapsedMs: 20_000 }, 400); // not the bot trap
  });
});

describe("the proxy's visit counts", () => {
  it("log a failed count without the error's message", async () => {
    seen = capture();
    const pending: Promise<unknown>[] = [];
    const event = { waitUntil: (p: Promise<unknown>) => pending.push(p) };
    const request = new NextRequest(`http://localhost/?utm_source=${c[1]}`, {
      headers: { "user-agent": "Mozilla/5.0 (Macintosh)" },
    });
    await handle(request, event as never, async () => {
      throw quoting(c[0]);
    });
    await Promise.all(pending);
    expect(seen()).toContain("visit count failed: Error");
    expectClean(seen(), c);
  });
});

describe("describeError", () => {
  it("names the error's class and codes, never its message", () => {
    const db = Object.assign(new Error(`duplicate key: ${c[0]}`), { name: "NeonDbError" });
    expect(describeError(Object.assign(db, { code: "23505" }))).toBe("NeonDbError 23505");
    const fetchFailed = new TypeError(`fetch failed: ${c[0]}`, {
      cause: Object.assign(new Error(c[1]), { code: "ECONNREFUSED" }),
    });
    expect(describeError(fetchFailed)).toBe("TypeError (cause ECONNREFUSED)");
    expect(describeError(`a thrown string: ${c[0]}`)).toBe("non-Error value");
  });

  it("drops a name or code that is not a plain identifier", () => {
    const odd = Object.assign(new Error("x"), { name: `Bad ${c[0]}`, code: `${c[1]} 1` });
    expect(describeError(odd)).toBe("Error");
  });
});

describe("error trackers and analytics", () => {
  // Services that receive whatever the code sends them. Adding one needs a scrubber and a
  // test like the ones above that runs a request through it; then allow it here.
  const TRACKERS = [
    "@sentry/",
    "@bugsnag/",
    "@datadog/",
    "@honeybadger-io/",
    "@logtail/",
    "@amplitude/",
    "@segment/",
    "@rollbar/",
    "rollbar",
    "posthog-js",
    "posthog-node",
    "mixpanel",
    "dd-trace",
    "newrelic",
    "logrocket",
    "@highlight-run/",
    "@vercel/otel",
  ];
  const ALLOWED: Record<string, string> = {
    // Page views only (path and referrer), cookie-free. The page sends it no custom events:
    // checked below.
    "@vercel/analytics": "page views only",
  };

  it("none is installed without a review", () => {
    const pkg = JSON.parse(readFileSync(path.join(process.cwd(), "package.json"), "utf8"));
    const names = Object.keys({ ...pkg.dependencies, ...pkg.devDependencies });
    const found = names.filter(
      (n) => !(n in ALLOWED) && TRACKERS.some((t) => (t.endsWith("/") ? n.startsWith(t) : n === t)),
    );
    expect(found).toEqual([]);
  });

  it("Vercel Analytics gets no custom events, so no form content can reach it", () => {
    const src = path.join(process.cwd(), "src");
    const importing = readdirSync(src, { recursive: true, encoding: "utf8" })
      .filter((f) => /\.(ts|tsx)$/.test(f))
      .filter((f) => readFileSync(path.join(src, f), "utf8").includes("@vercel/analytics"));
    // Only the page-view component, in the layout; never track() from a form or a button.
    expect(importing).toEqual([path.join("app", "layout.tsx")]);
    const layout = readFileSync(path.join(src, "app", "layout.tsx"), "utf8");
    expect(layout).toMatch(/import \{ Analytics \} from "@vercel\/analytics\/next";/);
  });
});
