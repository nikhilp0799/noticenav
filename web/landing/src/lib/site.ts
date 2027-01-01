/**
 * The public address. Its www variant and the old domain (both with and without www)
 * redirect here; the redirects are set in the Vercel project, not in code.
 */
export const SITE_ORIGIN = "https://noticenav.com";

/**
 * The one address search engines and link previews should use for the page. Next.js
 * writes the home page without a trailing slash, so it is the bare origin.
 */
export const CANONICAL_URL = SITE_ORIGIN;

/**
 * The base URL for this build, so link previews get absolute image URLs. Production is
 * always the public address, whatever domain Vercel lists first; a preview uses its own
 * branch or deployment URL, so its images come from that build. Anywhere else it is the
 * local server.
 */
export function siteUrl(env: Record<string, string | undefined> = process.env): URL {
  if (env.VERCEL_ENV === "production") return new URL(SITE_ORIGIN);
  const host = env.VERCEL_BRANCH_URL ?? env.VERCEL_URL;
  return new URL(host ? `https://${host}` : "http://localhost:3000");
}
