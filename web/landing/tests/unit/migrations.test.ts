import { readFile } from "node:fs/promises";
import path from "node:path";

import { afterEach, describe, expect, it, vi } from "vitest";

import { POST as postContact } from "@/app/api/contact/route";
import { POST as postSurvey } from "@/app/api/survey/route";
import { MESSAGES } from "@/lib/intake";
import {
  databaseUrl,
  hostOf,
  migrate,
  migrationFiles,
  migrationGate,
  pendingMigrations,
  statements,
} from "@/lib/migrate";
import { PgStore, localStore, setStore, type Row, type Sql } from "@/lib/store";

/** An in-memory Postgres with only the first migration applied: production after a deploy
 * whose `npm run db:migrate` was not run yet. */
async function storeAtFirstMigration(): Promise<PgStore> {
  const { PGlite } = await import("@electric-sql/pglite");
  const db = new PGlite();
  const sql: Sql = async (text, params) => (await db.query<Row>(text, params)).rows;
  await sql(
    "CREATE TABLE schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())",
  );
  const first = await readFile(
    path.join(process.cwd(), "db", "migrations", "001_init.sql"),
    "utf8",
  );
  for (const statement of statements(first)) await sql(statement);
  await sql("INSERT INTO schema_migrations (name) VALUES ('001_init.sql')");
  return new PgStore(sql);
}

let n = 0;
const post = (url: string, body: unknown) =>
  new Request(`http://localhost${url}`, {
    method: "POST",
    headers: { "content-type": "application/json", "x-forwarded-for": `203.0.113.${++n}` },
    body: JSON.stringify(body),
  });

const survey = {
  q1: ["tax"],
  q2: [],
  q3: "yes",
  q4: "about_3",
  worst: "",
  email: "early@example.org",
  palette: "harbor_sage",
  themeOverride: false,
  utm: {},
  website: "",
  elapsedMs: 9000,
  placement: "hero",
};
const contact = {
  kind: "investor",
  message: "Hello",
  name: "Pat",
  email: "pat@fund.example",
  organization: "",
  website: "",
  elapsedMs: 9000,
};

afterEach(() => {
  setStore(undefined);
  vi.restoreAllMocks();
});

describe("a database one migration behind the code (the 2026-12-24 outage)", () => {
  it("breaks the survey and the results page but not Talk to us, until it is migrated", async () => {
    const store = await storeAtFirstMigration();
    setStore(store);
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);

    // The survey fails: the insert names a column that doesn't exist, and nothing is kept,
    // not even the early-access email (it is saved after the answers).
    const failed = await postSurvey(post("/api/survey", survey));
    expect(failed.status).toBe(500);
    expect((await failed.json()).message).toBe(MESSAGES.failed);
    // The log names the error's kind, not its message (a message can quote a request's
    // value): SQLSTATE 42703 is "undefined column".
    expect(String(log.mock.calls[0]?.[1])).toMatch(/\b42703$/);
    expect(await store.sql("SELECT * FROM early_access")).toEqual([]);

    // Talk to us never touches the new column.
    expect((await postContact(post("/api/contact", contact))).status).toBe(200);
    expect(await store.contacts()).toHaveLength(1);

    // The results page's query fails the same way: "This page couldn't load".
    await expect(store.results()).rejects.toThrow(/placement/);

    // The gate names what is missing; applying it fixes both, keeping every row.
    expect(await pendingMigrations(store.sql)).toEqual([
      "002_survey_placement.sql",
      "003_offer_test.sql",
      "004_renewals_and_price_v2.sql",
    ]);
    const gate = await migrationGate({ DATABASE_URL: "x" }, () => store.sql);
    expect(gate.code).toBe(1);
    expect(gate.message).toContain(
      "002_survey_placement.sql, 003_offer_test.sql, 004_renewals_and_price_v2.sql",
    );
    expect(gate.message).toContain(
      "DATABASE_URL_UNPOOLED='<Neon direct connection string>' npm run db:migrate",
    );

    expect(await migrate(store.sql)).toEqual([
      "002_survey_placement.sql",
      "003_offer_test.sql",
      "004_renewals_and_price_v2.sql",
    ]);
    expect((await postSurvey(post("/api/survey", survey))).status).toBe(200);
    expect((await store.results()).placements).toEqual({ hero: 1 });
    expect(await store.contacts()).toHaveLength(1);
    expect(await migrationGate({ DATABASE_URL: "x" }, () => store.sql)).toMatchObject({ code: 0 });
  });
});

describe("the migration gate", () => {
  it("lists every migration for an empty database, and creates nothing while checking", async () => {
    const { PGlite } = await import("@electric-sql/pglite");
    const db = new PGlite();
    const sql: Sql = async (text, params) => (await db.query<Row>(text, params)).rows;
    expect(await pendingMigrations(sql)).toEqual(await migrationFiles());
    const [row] = await sql("SELECT to_regclass('public.schema_migrations') AS t");
    expect(row?.t).toBeNull();
  });

  it("has nothing to check without a database, except in a production build", async () => {
    const connect = () => {
      throw new Error("must not connect");
    };
    expect(await migrationGate({}, connect)).toMatchObject({ code: 0 });
    expect(await migrationGate({ VERCEL_ENV: "preview" }, connect)).toMatchObject({ code: 0 });
    const prod = await migrationGate({ VERCEL_ENV: "production" }, connect);
    expect(prod.code).toBe(1);
    expect(prod.message).toMatch(/neither DATABASE_URL nor DATABASE_URL_UNPOOLED is set/);
  });

  it("prefers Neon's direct connection, and logs only the host it read", async () => {
    const pooled = "postgresql://app:s3cret@ep-x-pooler.neon.tech/db";
    const direct = "postgresql://app:s3cret@ep-x.neon.tech/db";
    expect(databaseUrl({ DATABASE_URL: pooled })).toEqual({ name: "DATABASE_URL", url: pooled });
    expect(databaseUrl({ DATABASE_URL: pooled, DATABASE_URL_UNPOOLED: direct })).toEqual({
      name: "DATABASE_URL_UNPOOLED",
      url: direct,
    });
    expect(databaseUrl({})).toBeNull();
    expect(hostOf(direct)).toBe("ep-x.neon.tech");
    expect(hostOf("not a url")).toBe("an unreadable address");

    const store = await storeAtFirstMigration();
    await migrate(store.sql);
    let used = "";
    const ok = await migrationGate(
      { DATABASE_URL: pooled, DATABASE_URL_UNPOOLED: direct },
      (url) => {
        used = url;
        return store.sql;
      },
    );
    expect(used).toBe(direct);
    expect(ok.message).toBe(
      "db:check: read the database at DATABASE_URL_UNPOOLED (ep-x.neon.tech): it has every migration this code needs.",
    );
    expect(ok.message).not.toContain("s3cret");
  });

  it("runs before every build", async () => {
    const pkg = JSON.parse(await readFile(path.join(process.cwd(), "package.json"), "utf8")) as {
      scripts: Record<string, string>;
    };
    expect(pkg.scripts.build).toMatch(/^npm run db:check && /);
    expect(pkg.scripts["db:check"]).toBe("tsx scripts/check-migrations.ts");
  });
});

describe("migration 004 and the deploy already live", () => {
  it("keeps the previous deploy's writes working, as version 1 of the price test", async () => {
    const store = await localStore();
    // The statements the deploy before 004 runs, word for word.
    await store.sql(
      `INSERT INTO offer_visits (day, offer, count) VALUES (current_date, $1, 1)
       ON CONFLICT (day, offer) DO UPDATE SET count = offer_visits.count + 1`,
      ["case_pass"],
    );
    await store.sql(
      `INSERT INTO clicks (day, target, review, count) VALUES (current_date, $1, $2, 1)
       ON CONFLICT (day, target, review) DO UPDATE SET count = clicks.count + 1`,
      ["offer_case_pass", false],
    );
    await store.sql(
      `INSERT INTO survey_responses
         (schema_version, palette, theme_override, q1, q2, q3, q4, worst,
          utm_source, utm_medium, utm_campaign, placement)
       VALUES (2, 'harbor_sage', false, '{}', '{}', 'yes', 'per_case', NULL, NULL, NULL, NULL, 'hero')`,
    );
    const r = await store.results();
    expect(r.offerTests.map((t) => [t.version, t.offers[0]])).toEqual([
      [2, { key: "case_pass", visits: 0, clicks: 0 }],
      [1, { key: "case_pass", visits: 1, clicks: 1 }],
    ]);
    expect(r.questions.q4).toEqual({ per_case: 1 });
    expect(r.questions.urgentPrice).toEqual({});
  });
});
