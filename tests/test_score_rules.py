import sys; sys.path.insert(0, '.')
import io, contextlib
from core.score import score
from core.rules import message_intent, norm_company, build_payload, permissions
from core.schema import RawLead

def lead(**kw):
    d = dict(lead_id='X1', source='Event', company='Khan Traders', business_type='Retail shop', city='Delhi', employees='6 to 20',
             email_type='Free mail', mobile_masked='98XXXX1234', consent_email='Yes', consent_call='Yes', consent_whatsapp='Yes')
    d.update(kw); return RawLead(**d)

def test_city_never_changes_score():
    base = {'Source': 'Event', 'Business type': 'Retail shop', 'Employees': '6 to 20', 'Email type': 'Free mail',
            'GSTIN given': 'Yes', 'Visited pricing page': 'Yes', 'Asked for': 'Demo requested'}
    a = score({**base, 'City': 'Delhi'}); b = score({**base, 'City': 'Bareilly'})
    assert a.points == b.points

def test_score_explains_every_point():
    s = score({'Source': 'CA partner referral', 'Business type': 'Small manufacturer', 'Employees': '6 to 20', 'Email type': 'Company domain',
               'GSTIN given': 'Yes', 'Visited pricing page': 'Yes', 'Asked for': 'Pricing request'})
    assert sum(f.points for f in s.factors) == s.points and s.band == 'hot'

def test_hindi_and_english_same_label():
    assert message_intent('mujhe demo chahiye', None) == message_intent('I want a demo', None) == 'demo_request'

def test_payload_has_no_personal_data():
    p = build_payload(lead(form_message='Call Rahul on 9812345678'), 'unclear')
    s = p.model_dump_json().lower()
    assert 'rahul' not in s and 'khan' not in s and '98' not in s

def test_dnd_blocks_unless_asked():
    p = {x.channel: x.allowed for x in permissions(lead(do_not_disturb='Yes', asked_for='Pricing request'))}
    assert not any(p.values())
    q = {x.channel: x.allowed for x in permissions(lead(do_not_disturb='Yes', asked_for='Demo requested'))}
    assert q['call'] and not q['whatsapp'] and not q['email']

def test_company_name_match():
    assert norm_company('KHAN TRADERS') == norm_company('Khan Trader')


def test_l6_active_conversation_lasts_48_hours():
    # client answer, Q3: a rep conversation counts for 48 hours after the last contact
    from datetime import datetime
    from core.rules import Rules
    from core.schema import RawLead
    base = dict(lead_id='X', source='Event', company='A Co', business_type='Retail shop', city='Pune', employees='6 to 20',
                email_type='Company domain', mobile_masked='90XXXX1111', consent_email='Yes')
    now = datetime(2026, 11, 30, 10, 0)
    inside = Rules().process(RawLead(**base, last_rep_contact='2026-11-29T10:30:00'), now)[0]
    outside = Rules().process(RawLead(**base, last_rep_contact='2026-11-28T09:00:00'), now)[0]
    assert inside.in_conversation and not outside.in_conversation
