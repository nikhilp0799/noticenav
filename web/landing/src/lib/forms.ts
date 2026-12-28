/**
 * The survey, "Talk to us", early-access, click and next-step schemas, shared by the browser
 * and the server routes, so both check the same rules.
 */
import { z } from "zod";

import {
  CLICK_TARGETS,
  CONTACT_KINDS,
  DOCUMENTS,
  EMAIL_MAX,
  FAIR_PRICE,
  FOR_WHOM,
  HAPPENED,
  MESSAGE_MAX,
  NAME_MAX,
  NEXT_STEPS,
  NOTHING_WRONG,
  OFFER_TEST,
  ORG_MAX,
  PLACEMENTS,
  URGENT_PRICE,
  WORST_MAX,
  WOULD_USE,
} from "@/content/questions";
import { PALETTES } from "@/theme/palettes";
import { sanitiseUtm } from "./utm";

// No eval: zod would otherwise probe `new Function` once, which the page's content security
// policy (no 'unsafe-eval') blocks and the browser reports.
z.config({ jitless: true });

/** 2 (2026-12-25): Q4 gained "One price per case". 3 (2026-12-26): two optional questions,
 * who the letter was for and what one urgent letter is worth. */
export const SURVEY_SCHEMA_VERSION = 3;

const unique = <T>(items: readonly T[]) => new Set(items).size === items.length;

/** Trimmed; an empty string becomes null. */
const optionalText = (max: number, message: string) =>
  z
    .string()
    .trim()
    .max(max, message)
    .optional()
    .transform((v) => (v ? v : null));

/** An optional one-tap answer: unanswered ("" or missing) becomes null. */
const optionalChoice = <V extends string>(values: readonly [V, ...V[]]) =>
  z
    .union([z.enum(values), z.literal("")])
    .optional()
    .transform((v) => (v ? v : null));

const optionalEmail = z
  .string()
  .trim()
  .max(EMAIL_MAX)
  .optional()
  .transform((v) => (v ? v : null))
  .pipe(z.email("That email address doesn't look right.").nullable());

/** Spam fields every form carries: a honeypot people never see, and the time taken. */
const spamFields = {
  website: z.string().max(500).optional().default(""),
  elapsedMs: z.number().int().nonnegative().max(86_400_000),
};

export const surveySchema = z
  .object({
    q1: z.array(z.enum(DOCUMENTS.values)).max(DOCUMENTS.values.length).refine(unique),
    q2: z
      .array(z.enum(HAPPENED.values))
      .max(HAPPENED.values.length)
      .refine(unique)
      .refine((v) => !(v.includes(NOTHING_WRONG) && v.length > 1), {
        message: "“Nothing went wrong” can't be ticked with other answers.",
      }),
    q3: z.enum(WOULD_USE.values, { error: "Please choose yes, maybe or no." }),
    q4: z.enum(FAIR_PRICE.values, { error: "Please choose what feels fair." }),
    // Optional, and missing from a page loaded before they existed: stored as null.
    urgentPrice: optionalChoice(URGENT_PRICE.values),
    forWhom: optionalChoice(FOR_WHOM.values),
    worst: optionalText(WORST_MAX, `Please keep it under ${WORST_MAX} characters.`),
    email: optionalEmail,
    palette: z.enum(PALETTES),
    themeOverride: z.boolean(),
    utm: z.unknown().transform(sanitiseUtm),
    // Which of the page's two surveys sent it. Optional, so a page loaded before this field
    // existed can still send; it is then stored as not recorded (null).
    placement: z
      .enum(PLACEMENTS.values)
      .optional()
      .transform((v) => v ?? null),
    ...spamFields,
  })
  // "Who was the letter for?" and Q5 are asked only when Q1 has an answer; without one they
  // are dropped, never stored.
  .transform((s) => ({
    ...s,
    forWhom: s.q1.length > 0 ? s.forWhom : null,
    worst: s.q1.length > 0 ? s.worst : null,
  }));

export type SurveyInput = z.input<typeof surveySchema>;
export type Survey = z.output<typeof surveySchema>;

export const contactSchema = z.object({
  kind: z.enum(CONTACT_KINDS.values, { error: "Please tell us who you are." }),
  message: z
    .string()
    .trim()
    .min(1, "Please write your question or message.")
    .max(MESSAGE_MAX, `Please keep it under ${MESSAGE_MAX} characters.`),
  name: z.string().trim().min(1, "Please tell us your name.").max(NAME_MAX),
  email: z
    .string()
    .trim()
    .min(1, "Please give an email so we can reply.")
    .max(EMAIL_MAX)
    .pipe(z.email("That email address doesn't look right.")),
  organization: optionalText(ORG_MAX, `Please keep it under ${ORG_MAX} characters.`),
  ...spamFields,
});

/** The early-access box under "Remind me" and a planned price: the email alone. */
export const earlyAccessSchema = z.object({
  email: z
    .string()
    .trim()
    .min(1, "Please give your email.")
    .max(EMAIL_MAX)
    .pipe(z.email("That email address doesn't look right.")),
  ...spamFields,
});

export type EarlyAccess = z.output<typeof earlyAccessSchema>;

/**
 * A counted click. `review` is true when the page was opened with `?theme=` or `?offer=`.
 * `version` is the price test's version the page showed; a page loaded before versions
 * were sent showed version 1.
 */
export const clickSchema = z.object({
  target: z.enum(CLICK_TARGETS.values),
  review: z.boolean(),
  version: z.number().int().min(1).max(OFFER_TEST.version).optional().default(1),
});

export type Click = z.output<typeof clickSchema>;

/** An answer to "What would you need next?" after the Letter X-ray. */
export const nextStepSchema = z.object({
  answer: z.enum(NEXT_STEPS.values),
  review: z.boolean(),
});

export type NextStepAnswer = z.output<typeof nextStepSchema>;

export type ContactInput = z.input<typeof contactSchema>;
export type Contact = z.output<typeof contactSchema>;

/** The first message for each field that failed, keyed by field name. */
export function fieldErrors(error: z.ZodError): Record<string, string> {
  const out: Record<string, string> = {};
  for (const issue of error.issues) {
    const key = String(issue.path[0] ?? "form");
    out[key] ??= issue.message;
  }
  return out;
}
