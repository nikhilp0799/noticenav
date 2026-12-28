import { answered } from "@/lib/clicks";

/** Counts an answer to "What would you need next?": one more for that answer today. */
export async function POST(request: Request): Promise<Response> {
  return answered(request);
}
