# Automated Hotel Management System

A local Python 3.12 program for the Azzurro hotel simulation. It uses the standard library and needs no package installation.

## Run

From the extracted project folder, run `python -m unittest -v` for offline tests. For a new simulation, run `python -u hotel.py --rules day.json` and enter the hotel key at the hidden prompt or provide it through HOTEL_KEY. Start the day on the interview page. Use one process and a fresh working directory for each day. No rules file is required for automatic operation.

Keep state.json, the rules file and terminal logs private. They can contain guest information. Never commit credentials.

## Decisions

* hotel.py reads all pages of the hourly report, tracks event IDs and the feed cursor, and keeps cancellations from being undone by delayed events. Live room data determines occupancy and cleaner availability. The client spaces requests and backs off after temporary failures.
* policy.py filters by size, accessibility, floor preferences and readiness. A matching algorithm estimates how many future guests could still fit after each possible assignment. Only the current assignment is sent to the API.
* The desk dispatches two cleaners and one repair person. Keyword rules suggest message topics and reply text. Safety and refund topics trigger escalation. The program cannot authorize a refund.

## Live review

The final run used AI assistance during development and live operation. The assistant interpreted the leak notice, supplied room blocks and moves, clarified three booking comments and supplied ten of eleven replies through a local JSON file. The program sent the API requests. The score reflects this supervised run. Unfamiliar phrasing, negation and multilingual messages can confuse the automatic rules.

Example settings for a hypothetical day

```json
{
  "review_seconds": 8,
  "block": [301],
  "move": {"B123": 401},
  "bookings": {"B456": {"comment": "Floor 3 or higher"}},
  "replies": {"M1": {"topics": ["noise"], "text": "Sorry for the disturbance. We will check the corridor."}}
}
```

Use actual IDs from the current day. Review the destination for size, accessibility and safety before entering a move. The file is reread each cycle. Save valid JSON atomically. The default review delay is zero. The final used 32 real seconds for routine messages. Automatically detected safety concerns bypass the delay. A supplied reply is sent on the next cycle. The delay must fit the simulation speed and time already elapsed since receipt.
