import sys; sys.path.insert(0, '.')
from datetime import datetime
from core.routing import Router, next_working_time, add_working_minutes
from core.schema import LeadClean, ScoreOut

def ok(i='L1'): return LeadClean(lead_id=i, status='ok')
def hot(): return ScoreOut(lead_id='L1', points=80, band='hot', hot_threshold=66, factors=[])
MON = datetime(2026, 11, 30, 10, 0)

def test_first_choice():
    r = Router().route(ok(), None, 'Pune', 'Event', None, MON); assert r.rep_id == 'R1' and r.route_type == 'first_choice'

def test_leave_is_covered_by_named_cover_rep():
    # client answer, Q5: Priya covers Hubballi while Lavanya is away
    r = Router().route(ok(), hot(), 'Hubballi', 'Event', None, MON)
    assert r.rep_id == 'R13' and 'on leave' in r.fallback_reason

def test_leave_and_cover_full_gives_fallback_and_manager_alert():
    rt = Router(); rt.used[('R13', MON.date())] = 25
    r = rt.route(ok(), hot(), 'Hubballi', 'Event', None, MON)
    assert r.route_type == 'fallback' and 'on leave' in r.fallback_reason and r.alert_manager

def test_demo_lead_goes_to_field_when_inside_reps_full():
    rt = Router(); rt.used[('R12', MON.date())] = 25
    r = rt.route(ok(), None, 'Hyderabad', 'Event', 'Demo requested', MON); assert r.rep_id == 'R8'

def test_capacity_and_manager_queue():
    rt = Router()
    got = [rt.route(ok(f'L{i}'), None, 'Pune', 'Event', None, MON).rep_id for i in range(26)]
    assert got[:22] == ['R1'] * 22 and got[22] != 'R1'          # last 3 slots are kept for Hot leads
    assert rt.route(ok('H'), hot(), 'Pune', 'Event', None, MON).rep_id == 'R1'

def test_partner_flag():
    assert Router().route(ok(), None, 'Delhi', 'CA partner referral', None, MON).partner_flag

def test_clock_hours():
    assert next_working_time(datetime(2026, 11, 29, 11, 0)) == datetime(2026, 11, 30, 9, 30)      # Sunday -> Monday
    assert add_working_minutes(datetime(2026, 11, 30, 18, 15), 30) == datetime(2026, 12, 1, 9, 45)  # 15 min left today
    assert add_working_minutes(datetime(2026, 11, 30, 10, 0), 30) == datetime(2026, 11, 30, 10, 30)

def test_support_not_sold():
    c = LeadClean(lead_id='S', status='diverted_to_support', status_reason='customer'); assert Router().route(c, None, 'Pune', 'x', None, MON).route_type == 'support'
