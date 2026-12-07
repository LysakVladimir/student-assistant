# StudyPilot section 5 — implementation report

## Implemented
The existing first-notification setting is used. Every minute the bot derives due notifications from MySQL lessons, user timezone, first-notification time, saved Geoapify estimate and buffer. The existing `plan_text` supplies the daily schedule, parity, bag rules and gaps. The first message states that travel and departure times are preliminary. Preparation time is not shown in the summary and is not added to the departure time.

The departure time is first lesson start minus (saved estimated minutes + user buffer); preparation time is not part of it. The second ("time to get ready") notification is due at the departure time minus the user's preparation minutes, the only place where preparation time is used. For 13:00, 60 travel, 20 buffer and 30 preparation minutes the departure time is 11:40 and the notification is due at 11:10. Live Geoapify minutes affect message content only. The bot requests a fresh Telegram location once in the 10-minute window before the due time. Locations are voluntarily supplied, scoped by Telegram ID, held only in memory and expire after 15 minutes. If none is fresh or Geoapify fails, the second notification still arrives, explicitly without an actual travel time. Car and public-transit routing remain separate.

The APScheduler job is a minute-level trigger. Due times are rebuilt from persistent MySQL state every tick and on process restart, so schedule, address, transport, buffer and first-notification changes take effect without stale in-memory jobs. `agent_notifications` provides durable unique keys and parallel-worker deduplication; no schema change is required. The first-notification key retains the old `first_plan` format to avoid a duplicate on upgrade. A database claim occurs before Telegram submission: this is at-most-once. A process crash or Telegram failure after the claim can lose that one notification; this is the explicit tradeoff to minimize duplicates when Telegram accepted a message but its acknowledgement was lost. Multiple bot replicas must not poll Telegram simultaneously even though notification claims are protected.

`/study_test first` and `/study_test second` preview the two messages for `AI_ADMIN_TELEGRAM_ID` in that account's private chat only. They do not create delivery records or change scheduled jobs. This uses the existing admin ID setting.

## Files changed for section 5
`bot/notification_schedule.py` (new), `bot/main.py`, `bot/plan.py`, `bot/app_models.py`, `tests/test_study_notifications.py` (new), `IMPLEMENTATION_PROGRESS.md`, `IMPLEMENTATION_REPORT_5.md` (this file). Earlier uncommitted Geoapify work remains intact.

## Verification
60 automated tests pass, 0 fail; original suite was 57 after Geoapify work. New tests use fixed clocks and fake Telegram/Geoapify, verify 11:10 formula, preliminary summary, actual 75 minutes, changed buffer, missing location, user isolation, duplicate protection and restart in a fresh process against the same isolated SQLite database. Docker bot image builds. No real Telegram message or MySQL data was touched by tests.

## Manual acceptance without waiting for tomorrow
1. Set a test account as `AI_ADMIN_TELEGRAM_ID` in the local `.env` and restart only the bot (`docker compose up -d --build bot`). Do not change the bot token or other secrets.
2. In that account, create a lesson today with a supported campus, save an address, and confirm three `estimated_routes` rows. Use `/study_test first`; inspect schedule, parity, bag, gaps, preliminary minutes and departure time.
3. Use `/study_test second`; without a recent location it must say actual time is unavailable. Send location voluntarily through `/route` or the location button and repeat `/study_test second` within 15 minutes. Confirm actual Geoapify minutes appear.
4. For scheduled delivery, choose a test lesson and first-notification time within the next few minutes. The second due time is lesson start minus (estimate + buffer + the user's preparation minutes). Observe the two sends and `agent_notifications` keys. Restart the bot after a send and check that no duplicate appears. Never alter real users' settings for this check.
5. Change the test lesson, buffer or address; the next minute tick should use the new due time. Restore test settings afterward.

## Limits
The bot cannot obtain GPS in the background. A location prompt cannot guarantee that the user responds or that the route remains accurate. A location is valid for at most 15 minutes and disappears on restart. Real Telegram/Geoapify and existing MySQL deployment were not exercised in automated tests. The two daily message types are sent only on days with lessons. The second message requires a recognized first campus and a matching saved estimate; if either is missing, no second due time can be computed. At-most-once delivery may lose a notification on a crash or send error after reservation.
