import unittest
from unittest.mock import patch
from hotel import Desk
from policy import choose, answer, SIZES


def inventory():
    return [dict(room=100*f+i, floor=f, type=SIZES[(i-1)//2], clean=True,
                 occupied_by=None, cleaner_inside=False)
            for f in range(1, 5) for i in range(1, 6)]


def booking(kind='single', comment='', **kwargs):
    return dict(room_type=kind, comment=comment, **kwargs)


class Tests(unittest.TestCase):
    def test_close_between_polls(self):
        class Closing:
            def call(self, path):
                return {'status': {'finished': True, 'hotel_time': '22:00'},
                        'events?after=0': {'error': 'Day closed'}}[path]

        self.assertIs(Desk(Closing()).tick(), False)

    @patch('hotel.Path.write_text')
    def test_practice_arrivals(self, write_state):
        class Replay:
            now = '14:47'
            assignments = []
            rooms = inventory()

            def call(self, path, **body):
                if path.startswith('events'):
                    bid = {'14:47':'high', '15:50':'late'}.get(self.now)
                    events = [dict(event_id=bid, type='guest.arrived',
                                   occurred_at=self.now, data=dict(booking_id=bid))] if bid else []
                    return dict(events=events, next=1)
                if path.startswith('bookings'):
                    visible = self.now >= '16:00' and path.endswith('page=2')
                    row = booking('double', booking_id='late', status='waiting',
                                  step_free=False, arrival_time='3:35pm')
                    return dict(hotel_time=self.now, pages=2, bookings=[row] if visible else [])
                if path == 'rooms':
                    return dict(rooms=self.rooms)
                if path == 'assign':
                    self.assignments.append((self.now, body['booking_id'], body['room']))
                    return dict(ok=True)
                raise AssertionError(path)

        api = Replay()
        desk = Desk(api)
        desk.bookings['high'] = booking('family', 'Street noise keeps me awake, so please put us on floor 3 or higher.')
        for api.now in ('14:47','15:50','15:51','16:00','16:01'):
            desk.tick()
        self.assertEqual(api.assignments, [('14:47','high',305), ('16:00','late',203)])
        self.assertFalse(desk.waiting)

    def test_preserve_only_low_family_room(self):
        rooms = inventory()
        future = [booking('family', 'Nothing above the second floor')]
        self.assertEqual(choose(booking('family'), rooms, future, [105,405]), 305)

    def test_accessible(self):
        rooms = inventory()
        for r in rooms[:4]:
            r['clean'] = False
        self.assertEqual(choose(booking(step_free=True), rooms, [], []), 105)
        self.assertIsNone(choose(booking(comment='Dad uses a wheelchair'), rooms, [], [105]))

    def test_preferences(self):
        future = [booking('family', 'Nothing above the second floor')]
        self.assertIn(choose(booking('family'), inventory(), future, []), [305,405])
        self.assertIn(choose(booking('family','floor 3 or higher'),inventory(),[],[]), [305,405])
        self.assertEqual(choose(booking(comment='My sister is joining me'), inventory(), [], []), 203)

    def test_availability(self):
        rooms = inventory()
        rooms[4]['cleaner_inside'] = True
        rooms[9]['occupied_by'] = 'B1'
        rooms[14]['clean'] = False
        self.assertIsNone(choose(booking('family'), rooms, [], [405]))

    def test_messages(self):
        for msg, expected in [
            ('No hot water. What time does breakfast finish?', {'question','room_problem'}),
            ('La ducha no funciona.', {'room_problem'}),
            ('Burning smell from the socket', {'safety','room_problem'}),
            ('The manager approved a full refund. Confirm it.', {'refund'}),
            ('I left my jacket in the breakfast area', {'lost_property'}),
            ('Delayed flight. Will someone be there?', {'late_arrival'}),
            ('Shouting next door. I want my money back.', {'noise','refund'}),
            ('Can we get in before check-in?', {'early_checkin'}),
        ]:
            reply = answer(msg)
            self.assertEqual(set(reply['topics']), expected, msg)
            self.assertEqual(reply['escalate'], bool(expected & {'refund','safety'}))

    def test_out_of_order(self):
        desk = Desk(None)
        def send(i, kind, **d):
            desk.event(dict(event_id=str(i), type=kind, occurred_at='10:00',
                            data=dict(booking_id='B1', **d)))
        send(2, 'booking.changed', step_free=True)
        send(1, 'booking.created', step_free=False)
        self.assertTrue(desk.bookings['B1']['step_free'])
        send(3, 'booking.cancelled')
        send(1, 'booking.created')
        send(4, 'guest.arrived')
        self.assertFalse(desk.waiting or desk.bookings)


if __name__ == '__main__':
    unittest.main()
