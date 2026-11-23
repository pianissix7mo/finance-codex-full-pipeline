"""Offline regression tests for date-range batch scheduling."""
import unittest
from datetime import datetime, timezone

from studio.schedule import evenly_spaced_publish_times


class DateScheduleTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)

    def test_one_to_one_hundred_count_and_endpoints(self):
        for count in (1, 5, 80, 100):
            with self.subTest(count=count):
                slots = evenly_spaced_publish_times('2027-01-02', '2027-12-31', count, now=self.now)
                self.assertEqual(len(slots), count)
                self.assertEqual(slots[0]['utc'], '2027-01-03T01:00:00Z')
                if count > 1:
                    self.assertEqual(slots[-1]['utc'], '2028-01-01T01:00:00Z')
                self.assertEqual(len({item['utc'] for item in slots}), count)
                self.assertTrue(all(item['local'].split(' ')[1] == '20:00:00' for item in slots))

    def test_local_evening_across_daylight_saving(self):
        slots = evenly_spaced_publish_times(
            '2027-03-13', '2027-03-15', 3,
            now=datetime(2027, 3, 1, 12, tzinfo=timezone.utc),
        )
        self.assertEqual([x['utc'] for x in slots], [
            '2027-03-14T01:00:00Z', '2027-03-15T00:00:00Z',
            '2027-03-16T00:00:00Z',
        ])
        self.assertTrue(slots[0]['local'].endswith('EST'))
        self.assertTrue(slots[-1]['local'].endswith('EDT'))
        self.assertTrue(all(x['local'].split(' ')[1] == '20:00:00' for x in slots))

    def test_dense_date_range_keeps_unique_utc_slots(self):
        slots = evenly_spaced_publish_times('2027-01-02', '2027-01-10', 100, now=self.now)
        self.assertEqual(len({x['utc'] for x in slots}), 100)
        self.assertTrue(slots[0]['local'].split(' ')[1] == '20:00:00')
        self.assertTrue(slots[-1]['local'].split(' ')[1] == '20:00:00')
        self.assertTrue(any(x['local'].split(' ')[1] != '20:00:00' for x in slots[1:-1]))

    def test_changeable_local_publish_clock(self):
        slots = evenly_spaced_publish_times(
            '2027-01-02', '2027-01-05', 4, now=self.now, publish_time='19:30',
        )
        self.assertTrue(all(x['local'].split(' ')[1] == '19:30:00' for x in slots))
        for invalid in ('24:00', '20:60', '8:00', '20:00:00', ''):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'HH:MM'):
                evenly_spaced_publish_times(
                    '2027-01-02', '2027-01-05', 4, now=self.now, publish_time=invalid,
                )

    def test_two_calendar_year_boundary(self):
        valid = evenly_spaced_publish_times('2027-01-02', '2028-12-31', 2, now=self.now)
        self.assertEqual(valid[-1]['local'], '2028-12-31 20:00:00 EST')
        with self.assertRaisesRegex(ValueError, '两年后'):
            evenly_spaced_publish_times('2027-01-02', '2029-01-01', 2, now=self.now)
        late_use = datetime(2027, 1, 2, 2, tzinfo=timezone.utc)  # Jan 1 at 21:00 Toronto
        accepted = evenly_spaced_publish_times('2027-01-02', '2029-01-01', 2, now=late_use)
        self.assertEqual(accepted[-1]['local'], '2029-01-01 20:00:00 EST')
        with self.assertRaisesRegex(ValueError, '两年后'):
            evenly_spaced_publish_times('2027-01-02', '2029-01-02', 2, now=self.now)

    def test_leap_day_two_years(self):
        now = datetime(2028, 3, 1, 3, tzinfo=timezone.utc)  # Feb 29 at 22:00 Toronto
        slots = evenly_spaced_publish_times('2028-03-01', '2030-02-28', 2, now=now)
        self.assertEqual(slots[-1]['local'], '2030-02-28 20:00:00 EST')

    def test_reject_invalid_dates_and_counts(self):
        failures = [
            ('2027-01-02', '2027-01-03', 0),
            ('2027-01-02', '2027-01-03', 101),
            ('2026-12-31', '2027-01-03', 2),
            ('2027-02-31', '2027-03-01', 2),
            ('2027/01/02', '2027-03-01', 2),
            ('2027-01-03', '2027-01-02', 2),
            ('2027-01-02', '2027-01-02', 2),
            ('2029-01-02', '2029-01-03', 1),
        ]
        for start, end, count in failures:
            with self.subTest(start=start, end=end, count=count):
                with self.assertRaises(ValueError):
                    evenly_spaced_publish_times(start, end, count, now=self.now)

    def test_today_after_8pm_is_already_past(self):
        with self.assertRaisesRegex(ValueError, '已过'):
            evenly_spaced_publish_times(
                '2027-01-01', '2027-01-03', 2,
                now=datetime(2027, 1, 2, 2, tzinfo=timezone.utc),
            )


if __name__ == '__main__':
    unittest.main()
