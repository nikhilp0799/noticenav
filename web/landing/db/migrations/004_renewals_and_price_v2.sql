-- Founder feedback of 2026-12-26: version 2 of the planned-price test, the "What would you
-- need next?" question after the Letter X-ray, and two optional survey questions. Only new
-- tables and new nullable columns, so the deploy already live keeps working once this is
-- applied: it goes on writing version 1 of the price test to offer_visits and clicks
-- (003), which stay as they are and keep that version's counts.

-- Version 2 onward of the planned-price test: visitors assigned each price, per day and
-- version. The version is in the key, so the versions are never added together.
CREATE TABLE offer_test_visits (
  day date NOT NULL,
  version smallint NOT NULL CHECK (version >= 2),
  offer text NOT NULL CHECK (offer IN ('case_pass', 'pack_3')),
  count integer NOT NULL DEFAULT 0,
  PRIMARY KEY (day, version, offer)
);

-- Clicks on each price, per day and version; clicks made while reviewing kept apart.
CREATE TABLE offer_test_clicks (
  day date NOT NULL,
  version smallint NOT NULL CHECK (version >= 2),
  offer text NOT NULL CHECK (offer IN ('case_pass', 'pack_3')),
  review boolean NOT NULL DEFAULT false,
  count integer NOT NULL DEFAULT 0,
  PRIMARY KEY (day, version, offer, review)
);

-- Answers to "What would you need next?" after the Letter X-ray: a daily count per answer,
-- with no visitor id. Answers given while reviewing are kept apart.
CREATE TABLE next_steps (
  day date NOT NULL,
  answer text NOT NULL CHECK (answer IN ('check_reply', 'next_letter', 'reminder', 'done')),
  review boolean NOT NULL DEFAULT false,
  count integer NOT NULL DEFAULT 0,
  PRIMARY KEY (day, answer, review)
);

-- Two optional survey questions (survey version 3). Rows from before stay NULL, as does an
-- answer left blank.
ALTER TABLE survey_responses
  ADD COLUMN for_whom text CHECK (for_whom IN ('me', 'family', 'work'));
ALTER TABLE survey_responses
  ADD COLUMN urgent_price text CHECK (
    urgent_price IN ('nothing', 'about_2', 'about_5', 'about_10', 'more')
  );
