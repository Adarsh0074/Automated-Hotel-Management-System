"""Run one day. Start before pressing Start on the interview page."""
import argparse
import getpass
import http.client
import json
import os
from pathlib import Path
import time
import traceback
from policy import answer, choose


class API:
    def __init__(self):
        key = os.getenv('HOTEL_KEY') or getpass.getpass('Hotel key: ')
        self.headers = {'Authorization': 'Bearer '+key, 'Content-Type': 'application/json'}
        self.conn = http.client.HTTPSConnection('ai-interview.azzurrohotels.com', timeout=5)
        self.last = 0
        self.now = ''

    def call(self, path, **body):
        time.sleep(max(0, self.last + .27 - time.monotonic()))
        self.last = time.monotonic()
        try:
            self.conn.request('POST' if body else 'GET', '/api/hotel/v1/'+path,
                              json.dumps(body) if body else None, self.headers)
            res = self.conn.getresponse()
            data = json.loads(res.read())
        except Exception:
            self.conn.close()
            raise
        self.now = data.get('hotel_time', self.now)
        if body:
            print(self.now, path, {k:v for k,v in body.items() if k!='text'}, res.status, data)
        if res.status in (401,403):
            raise SystemExit('Check API authorization')
        if res.status == 429 or res.status >= 500:
            time.sleep(1)
            raise RuntimeError(res.status)
        return data


class Desk:
    def __init__(self, api, rules_file=None):
        self.api = api
        self.rules_file = rules_file
        self.bookings = {}
        self.seen = set()
        self.after = 0
        self.waiting = {}
        self.messages = {}
        self.received = {}
        self.repairs = {}
        self.uncertain = {}
        self.busy = None
        self.dirty = {}
        self.rooms = {}
        self.last_check = 0
        self.rules = {}
        self.closed = set()
        self.updates = {}
        self.report_hour = ''
        self.next_lookup = 0
        self.assigned = set()

    def report(self):
        page = 1
        while True:
            data = self.api.call('bookings?page='+str(page))
            for b in data['bookings']:
                bid = b['booking_id']
                if bid in self.closed:
                    continue
                if b['status'] == 'waiting' and bid not in self.assigned:
                    self.waiting.setdefault(bid, data['hotel_time'])
                if bid in self.bookings:
                    continue
                self.bookings[bid] = b
                for _, _, patch in sorted(self.updates.get(bid, [])):
                    b.update(patch)
                if b.get('arrival_time'):
                    print(b['booking_id'], b['room_type'], b['step_free'], b['arrival_time'], b['comment'])
            if page >= data.get('pages',1):
                self.report_hour = data['hotel_time'][:2]
                return
            page += 1

    def event(self, e):
        if e['event_id'] in self.seen:
            return
        self.seen.add(e['event_id'])
        t, d = e['type'], e['data']
        print(e['occurred_at'], t, d)
        bid = d.get('booking_id')
        if bid in self.closed and t.startswith(('booking.', 'guest.arrived')):
            return
        if t == 'booking.created':
            self.bookings[bid] = d.copy()
        elif t == 'booking.changed':
            self.updates.setdefault(bid, []).append((e['occurred_at'], e['event_id'], d.get('changes',d)))
        elif t == 'guest.arrived':
            if bid not in self.assigned:
                self.waiting[bid] = e['occurred_at']
        elif t in ('guest.checked_out','booking.cancelled'):
            self.closed.add(bid)
            self.waiting.pop(bid, None)
            self.bookings.pop(bid, None)
            if t == 'guest.checked_out':
                self.dirty[d['room']] = e['occurred_at']
        elif t == 'cleaning.finished':
            self.dirty.pop(d['room'], None)
        elif t == 'repair.finished':
            for mid, n in list(self.uncertain.items()):
                if n == d['room']:
                    self.repairs.pop(mid, None)
                    del self.uncertain[mid]
            if self.busy == d['room']:
                self.busy = None
        elif t == 'message.received':
            self.messages[d['message_id']] = d
            self.received[d['message_id']] = time.monotonic()
            print('Suggested topics', answer(d['text'])['topics'])
        elif t == 'notice':
            print('URGENT NOTICE', d['text'], flush=True)
        if bid in self.bookings and t.startswith('booking.'):
            for _, _, patch in sorted(self.updates.get(bid, [])):
                self.bookings[bid].update(patch)

    def respond(self):
        for mid, d in list(self.messages.items()):
            reply = answer(d['text'])
            override = self.rules.get('replies', {}).get(mid)
            if override:
                reply.update(override)
                reply['escalate'] = bool({'refund', 'safety'} & set(reply['topics']))
            elif 'safety' not in reply['topics']:
                # Optional review window. Keep the automatic fallback inside
                # the shortest deadline even when running unattended.
                delay = min(32, self.rules.get('review_seconds', 0))
                if time.monotonic() - self.received[mid] < delay:
                    continue
            if 'room_problem' in reply['topics']:
                self.repairs[mid] = d['booking_id']
            result = self.api.call('reply', message_id=mid, **reply)
            if 'error' not in result or 'already' in str(result).lower():
                del self.messages[mid]

    def service(self):
        rooms = self.api.call('rooms')['rooms']
        self.rooms = {r['room']:r for r in rooms}
        occupied = {r['occupied_by']:r['room'] for r in rooms if r['occupied_by']}
        for mid, bid in list(self.repairs.items()):
            if self.busy:
                break
            room = occupied.get(bid) or self.bookings.get(bid,{}).get('room')
            if room:
                try:
                    result = self.api.call('repair', room=room)
                except (OSError, RuntimeError, http.client.HTTPException):
                    self.uncertain[mid] = room
                    raise
                if 'error' not in result:
                    self.busy = room
                    del self.repairs[mid]
        blocked = set(self.rules.get('block', []))
        for bid, n in self.rules.get('move', {}).items():
            if bid in occupied and occupied[bid] != n:
                r = self.rooms[n]
                if r['clean'] and not r['occupied_by'] and not r['cleaner_inside']:
                    if 'error' not in self.api.call('assign', booking_id=bid, room=n):
                        r['occupied_by'] = bid
        for bid in sorted(self.waiting, key=self.waiting.get):
            if bid in occupied:
                self.assigned.add(bid)
                del self.waiting[bid]
                continue
            b = self.bookings.get(bid)
            if not b:
                print('Unknown booking', bid)
                continue
            future = [v for k,v in self.bookings.items() if k != bid and k not in occupied
                      and k not in self.assigned and v.get('arrival_time')]
            n = choose(b, rooms, future, blocked)
            if n and 'error' not in self.api.call('assign', booking_id=bid, room=n):
                self.rooms[n]['occupied_by'] = bid
                self.assigned.add(bid)
                del self.waiting[bid]
        slots = 2 - sum(bool(r['cleaner_inside']) for r in rooms)
        for r in sorted(rooms, key=lambda r:self.dirty.get(r['room'],'06:00')):
            if slots <= 0:
                break
            if not (r['occupied_by'] or r['clean'] or r['cleaner_inside']):
                if 'error' not in self.api.call('clean', room=r['room']):
                    slots -= 1
        Path('state.json').write_text(json.dumps(dict(time=self.api.now, rooms=rooms,
            bookings=self.bookings, waiting=self.waiting, repairs=self.repairs), indent=2))
        self.last_check = time.monotonic()

    def tick(self):
        data = self.api.call('events?after='+str(self.after))
        if 'events' not in data:
            # Closing time can fall between the last status check and this poll.
            status = self.api.call('status')
            if status.get('finished'):
                print('Day complete', status)
                return False
            raise RuntimeError(data.get('error', 'Missing event feed'))
        events = data['events']
        for event in events:
            self.event(event)
        self.after = data['next']
        file = self.rules_file
        rules = json.loads(file.read_text(encoding='utf-8-sig')) if file and file.exists() else {}
        changed = rules != self.rules
        self.rules = rules
        self.respond()
        unknown = self.waiting.keys() - self.bookings.keys()
        if self.api.now[:2] != self.report_hour or (unknown and time.monotonic() >= self.next_lookup):
            self.report()
            self.next_lookup = time.monotonic()+6
        for bid, patch in rules.get('bookings', {}).items():
            if bid in self.bookings:
                self.bookings[bid].update(patch)
        if events or changed or self.waiting or (self.repairs and not self.busy) or time.monotonic()-self.last_check > 18:
            self.service()
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rules', type=Path, help='Optional notice instructions for this day only')
    args = parser.parse_args()
    api = API()
    desk = Desk(api, args.rules)
    print('Waiting for active hotel day')
    active = False
    check = 0
    while True:
        try:
            if not active or time.monotonic() > check:
                status = api.call('status')
                if status.get('finished') or 'error' in status:
                    if active and status.get('finished'):
                        print('Day complete', status)
                        return
                    time.sleep(2)
                    continue
                print('Hotel', status)
                if not active:
                    desk.report()
                    active = True
                check = time.monotonic()+30
            if not desk.tick():
                return
            time.sleep(1.6)
        except (OSError, RuntimeError, http.client.HTTPException) as exc:
            print('Temporary failure', exc)
            time.sleep(1)
        except Exception:
            traceback.print_exc()
            time.sleep(2)


if __name__ == '__main__':
    main()
