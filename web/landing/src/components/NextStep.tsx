"use client";

import { useEffect, useRef, useState } from "react";

import { NEXT } from "@/content/copy";
import { NEXT_STEPS, type NextStep as Answer } from "@/content/questions";
import { useBridge } from "./SurveyBridge";

/**
 * The one-tap question after the Letter X-ray. A tap counts that answer (once per page
 * view) and says thanks; nothing else is recorded. Buttons rather than radios, so one tap
 * or one Enter answers it and arrow keys never do.
 */
export function NextStep() {
  const { answerNext } = useBridge();
  const [answer, setAnswer] = useState<Answer | null>(null);
  const thanks = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (answer) thanks.current?.focus();
  }, [answer]);

  return (
    <div className="mt-8 rounded-3xl bg-surface p-6 shadow-soft sm:p-8">
      <h3 id="next-step-title" className="text-xl font-bold sm:text-2xl">
        {NEXT.title}
      </h3>
      {answer ? (
        <p ref={thanks} tabIndex={-1} role="status" className="mt-3 text-lg">
          <span className="font-semibold text-success">{NEXT.thanks}</span>{" "}
          {NEXT.chosen(NEXT_STEPS.label[answer])}
        </p>
      ) : (
        <>
          <p id="next-step-hint" className="mt-2 text-muted">
            {NEXT.hint}
          </p>
          <div
            role="group"
            aria-labelledby="next-step-title"
            aria-describedby="next-step-hint"
            className="mt-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap"
          >
            {NEXT_STEPS.values.map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => {
                  answerNext(v);
                  setAnswer(v);
                }}
                className="inline-flex min-h-12 items-center rounded-full border-2 border-border bg-surface px-5 py-2.5 text-left text-lg font-semibold text-brand-strong transition hover:border-brand-strong"
              >
                {NEXT_STEPS.label[v]}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
