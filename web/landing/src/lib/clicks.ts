/**
 * Counts for "Remind me", the planned prices and the "What would you need next?" answers. A
 * click or answer adds one to a daily count; nothing else about it is kept. Like the
 * forms, it is size-limited, rate limited (the sender's address only as an in-memory HMAC)
 * and capped across everyone. A refused or failed count never shows the visitor an error.
 */
import type { z } from "zod";

import { clickSchema, nextStepSchema } from "./forms";
import { CLICK_DAILY_CAP, CLICK_LIMITER, NEXT_STEP_DAILY_CAP, NEXT_STEP_LIMITER } from "./limits";
import { describeError } from "./log-safe";
import { senderKey, type RateLimiter } from "./rate-limit";
import { getStore, type PgStore } from "./store";

const MAX_BODY_CHARS = 200;

function reply(status: number, counted: boolean): Response {
  return Response.json(
    { ok: status < 300, counted },
    {
      status,
      headers: { "Cache-Control": "no-store" },
    },
  );
}

type Tally<S extends z.ZodType> = {
  name: string;
  schema: S;
  kind: "click" | "next";
  cap: number;
  count: (db: PgStore, data: z.output<S>) => Promise<void>;
};

async function tally<S extends z.ZodType>(
  request: Request,
  limiter: RateLimiter,
  store: () => Promise<PgStore | null>,
  { name, schema, kind, cap, count }: Tally<S>,
): Promise<Response> {
  const text = await request.text();
  if (text.length > MAX_BODY_CHARS) return reply(413, false);
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return reply(400, false);
  }
  const parsed = schema.safeParse(raw);
  if (!parsed.success) return reply(400, false);
  if (!limiter.allow(senderKey(request.headers))) return reply(429, false);
  try {
    const db = await store();
    if (!db) return reply(503, false);
    if ((await db.recent(kind)) >= cap) return reply(503, false);
    await count(db, parsed.data);
  } catch (error) {
    // The error's kind only: never its message, the request, its headers or its body.
    console.error(`noticewise ${name}: count failed:`, describeError(error));
    return reply(500, false);
  }
  return reply(200, true);
}

/** A click on "Remind me" or a planned price. */
export function counted(
  request: Request,
  limiter: RateLimiter = CLICK_LIMITER,
  store: () => Promise<PgStore | null> = getStore,
): Promise<Response> {
  return tally(request, limiter, store, {
    name: "click",
    schema: clickSchema,
    kind: "click",
    cap: CLICK_DAILY_CAP,
    count: (db, c) => db.countClick(c.target, c.review, c.version),
  });
}

/** An answer to "What would you need next?". */
export function answered(
  request: Request,
  limiter: RateLimiter = NEXT_STEP_LIMITER,
  store: () => Promise<PgStore | null> = getStore,
): Promise<Response> {
  return tally(request, limiter, store, {
    name: "next step",
    schema: nextStepSchema,
    kind: "next",
    cap: NEXT_STEP_DAILY_CAP,
    count: (db, a) => db.countNextStep(a.answer, a.review),
  });
}
