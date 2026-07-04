# PostgreSQL -> MySQL Migration Report

- **Date:** 2026-07-04 08:39:08 UTC
- **Source:** postgres://ep-raspy-mouse-ap53wk9k-pooler.c-7.us-east-1.aws.neon.tech:5432/neondb (schema `public`)
- **Target:** mysql://82.25.121.115:3306/u445193631_question_bank
- **Duration:** 53.9s
- **Tables:** 14

## Tables

| Table | Source rows | Target rows | Status |
|---|---:|---:|---|
| accounts | 0 | 0 | OK |
| attempt_answers | 923 | 923 | OK |
| attempts | 37 | 37 | OK |
| bookmarks | 3 | 3 | OK |
| chapters | 36 | 36 | OK |
| exams | 2 | 2 | OK |
| question_sets | 201 | 201 | OK |
| questions | 5022 | 5022 | OK |
| sessions | 0 | 0 | OK |
| subjects | 7 | 7 | OK |
| topics | 102 | 102 | OK |
| user_access | 0 | 0 | OK |
| users | 8 | 8 | OK |
| verification_tokens | 0 | 0 | OK |

## Warnings

- exams.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- users.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- users.role: unknown user-defined type 'role' -> LONGTEXT
- verification_tokens: no primary key (resume falls back to full restart)
- subjects.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- subjects.exam_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- accounts.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- accounts.user_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- sessions.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- sessions.user_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- user_access.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- user_access.user_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- user_access.allowed_exam_ids: array type '_text' mapped to JSON (values stored as JSON lists)
- chapters.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- chapters.subject_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- topics.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- topics.chapter_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- question_sets.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- question_sets.exam_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- question_sets.subject_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- question_sets.chapter_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- question_sets.topic_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- question_sets.difficulty: unknown user-defined type 'difficulty' -> LONGTEXT
- attempts.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- attempts.user_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- attempts.question_set_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.exam_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.subject_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.chapter_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.topic_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.question_set_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- questions.correct_option: unknown user-defined type 'option' -> LONGTEXT
- questions.difficulty: unknown user-defined type 'difficulty' -> LONGTEXT
- attempt_answers.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- attempt_answers.attempt_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- attempt_answers.question_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- attempt_answers.selected_option: unknown user-defined type 'option' -> LONGTEXT
- bookmarks.id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- bookmarks.user_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
- bookmarks.question_id: LONGTEXT not usable as PK/FK in MySQL -> VARCHAR(255)
