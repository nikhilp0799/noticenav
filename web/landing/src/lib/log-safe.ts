/**
 * What a log line may say about an error: its class and codes, never its message. A
 * database error's message can quote the value it refused ("invalid input syntax for type
 * ...: "<value>""), and that value came from someone's request body, which may hold an
 * email or a line from a letter. The SQLSTATE or system code (23514, ECONNREFUSED) is
 * enough to tell what went wrong. README Step 7, the letter rule; tested in
 * tests/unit/privacy.test.ts.
 */

const NAME = /^[A-Za-z][A-Za-z0-9]{0,39}$/;
const CODE = /^[A-Z0-9_]{1,40}$/;

function codeOf(value: unknown): string | null {
  if (typeof value !== "object" || value === null) return null;
  const code = (value as { code?: unknown }).code;
  return typeof code === "string" && CODE.test(code) ? code : null;
}

export function describeError(error: unknown): string {
  if (!(error instanceof Error)) return "non-Error value";
  const parts = [NAME.test(error.name) ? error.name : "Error"];
  const code = codeOf(error);
  if (code) parts.push(code);
  const cause = codeOf(error.cause);
  if (cause) parts.push(`(cause ${cause})`);
  return parts.join(" ");
}
