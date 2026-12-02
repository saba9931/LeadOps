"""Bring leads in from a file, a link or another system (CSV, Excel, JSON).
Turns any table into RawLead rows. Rules of this layer:
  - names, emails and full mobile numbers are never kept: mobile is masked here, email is reduced to Free mail / Company domain
  - text that goes to an outside AI (business type, source, city, size) is forced onto fixed lists or a short letters-only value
  - a row with a problem is skipped and reported with its reason; nothing is silently dropped (L9)
"""
from __future__ import annotations
import csv, io, json, re, ipaddress, socket, urllib.request, urllib.parse
from .schema import RawLead

MAX_ROWS = 500
MAX_BYTES = 4_000_000

BUSINESS = ["Retail shop", "Restaurant or cafe", "Clinic or pharmacy", "Wholesale distributor", "Small manufacturer", "Services firm"]
SOURCES = ["Paid search", "Paid social", "Webinar", "Website organic", "Event", "CA partner referral", "Software directory"]
BANDS = ["1 to 5", "6 to 20", "21 to 100", "101 to 250", "250+"]
ASKED = ["Demo requested", "Callback requested", "Pricing request", "Download", "Webinar sign-up", "None"]
FREE = {"gmail.com", "yahoo.com", "yahoo.in", "outlook.com", "hotmail.com", "rediffmail.com", "live.com", "icloud.com", "proton.me", "protonmail.com", "ymail.com"}

def _k(s) -> str: return re.sub(r"[^a-z0-9]", "", str(s).lower())

# normalised header -> field. The data-pack headers are listed first; common CRM names are added.
ALIASES = {
    "lead_id": ["leadid", "id", "leadno", "leadnumber", "crmid"],
    "arrived_day": ["day", "arrivedday"],
    "source": ["source", "leadsource", "channel"],
    "campaign": ["campaign", "campaignname"],
    "company": ["company", "companyname", "business", "businessname", "organisation", "organization"],
    "business_type": ["businesstype", "industry", "segment", "category"],
    "city": ["city", "town", "location"],
    "employees": ["employeesreported", "employees", "size", "companysize", "noofemployees", "headcount"],
    "role": ["role", "designation", "jobtitle"],
    "email_type": ["emailtype"],
    "email": ["email", "emailid", "emailaddress", "mail"],
    "mobile": ["mobilemasked", "mobile", "phone", "mobileno", "phonenumber", "contactnumber"],
    "phone_check": ["phonecheck"],
    "gstin_given": ["gstingiven", "gstin", "gst", "gstnumber"],
    "consent_email": ["consentemail", "emailconsent"],
    "consent_whatsapp": ["consentwhatsapp", "whatsappconsent"],
    "consent_call": ["consentcall", "callconsent"],
    "do_not_disturb": ["donotdisturb", "dnd"],
    "asked_for": ["askedfor", "request", "enquirytype", "action"],
    "pages_viewed": ["pagesviewed", "pageviews", "pages"],
    "last_rep_contact": ["lastrepcontact", "lastcontact", "lastrepnote"],
    "visited_pricing_page": ["visitedpricingpage", "pricingpage", "visitedpricing"],
    "attended_webinar": ["attendedwebinar", "webinar"],
    "form_message": ["formmessage", "message", "notes", "comments", "remarks"],
}
LOOKUP = {a: f for f, al in ALIASES.items() for a in al}

def _yn(v) -> str:
    return "Yes" if str(v).strip().lower() in {"yes", "y", "true", "1", "t", "opted in", "opt-in", "given", "valid"} else "No"

def _match(v, options: list[str], loose: dict[str, str] | None = None):
    s = _k(v)
    for o in options:
        if _k(o) == s: return o
    for key, o in (loose or {}).items():
        if key in s: return o
    return None

def _band(v) -> str | None:
    m = _match(v, BANDS)
    if m: return m
    nums = [int(n) for n in re.findall(r"\d+", str(v))]
    if not nums: return None
    n = max(nums) if len(nums) > 1 else nums[0]
    return "1 to 5" if n <= 5 else "6 to 20" if n <= 20 else "21 to 100" if n <= 100 else "101 to 250" if n <= 250 else "250+"

def mask_mobile(v) -> tuple[str, str]:
    """Returns (masked, phone_check). Full numbers are reduced to 98XXXX5501 and never stored."""
    s = str(v or "").strip()
    if re.fullmatch(r"\d{2}X{2,}\d{2,4}", s, re.I): return s.upper(), "Valid format"
    d = re.sub(r"\D", "", s)
    d = d[-10:] if len(d) >= 10 and d[-10] in "6789" else d
    if len(d) == 10 and d[0] in "6789": return d[:2] + "XXXX" + d[-4:], "Valid format"
    return (d[:2] + "XXXX" + d[-4:] if len(d) >= 6 else "XXXXXXXXXX"), "Invalid format"

def read_table(data: bytes, name: str = "") -> list[dict]:
    """CSV, TSV, Excel (.xlsx) or JSON -> list of dicts (header -> value)."""
    if len(data) > MAX_BYTES: raise ValueError(f"File is over {MAX_BYTES // 1_000_000} MB. Split it into smaller files.")
    n = name.lower()
    head = data[:4]
    if n.endswith((".xlsx", ".xlsm")) or head[:2] == b"PK":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        best = None
        for ws in wb.worksheets:                       # use the sheet that has the most recognisable headers
            rows = list(ws.iter_rows(values_only=True))
            for i, r in enumerate(rows[:12]):
                hits = sum(1 for c in r if c is not None and _k(c) in LOOKUP)
                if hits >= 3 and (best is None or hits > best[0]): best = (hits, rows, i)
        if not best: raise ValueError("No sheet with lead columns found. Headers such as Company, City, Source, Business type are needed.")
        _, rows, hi = best
        hdr = [str(c).strip() if c is not None else "" for c in rows[hi]]
        return [dict(zip(hdr, r)) for r in rows[hi + 1:] if any(c not in (None, "") for c in r)]
    text = data.decode("utf-8-sig", errors="replace")
    if n.endswith(".json") or text.lstrip()[:1] in "[{":
        j = json.loads(text)
        if isinstance(j, dict): j = j.get("leads") or j.get("data") or j.get("rows") or [j]
        if not isinstance(j, list) or not all(isinstance(x, dict) for x in j): raise ValueError("JSON must be a list of lead objects.")
        return j
    dialect = csv.excel_tab if (text.split("\n", 1)[0].count("\t") > text.split("\n", 1)[0].count(",")) else csv.excel
    return [r for r in csv.DictReader(io.StringIO(text), dialect=dialect) if any((v or "").strip() for v in r.values() if isinstance(v, str))]

def normalise(rows: list[dict]) -> dict:
    """Rows -> {leads: [RawLead dict], skipped: [{row, lead_id, reason}], notes: [...], columns: {...}}"""
    if not rows: raise ValueError("The file has no lead rows.")
    cols = {}
    for h in rows[0].keys():
        f = LOOKUP.get(_k(h))
        if f and f not in cols.values(): cols[h] = f
    fields = set(cols.values())
    need = {"company", "city", "business_type", "source", "employees"}
    missing = sorted(need - fields)
    if missing: raise ValueError("Missing columns: " + ", ".join(missing) + ". Download the template to see the expected headers.")
    notes = []
    if "mobile" not in fields: notes.append("No mobile column: every lead is treated as having no valid phone.")
    if not ({"consent_email", "consent_whatsapp", "consent_call"} & fields): notes.append("No consent columns: every lead is treated as NOT consented, so nothing will be sent automatically.")
    if "do_not_disturb" not in fields: notes.append("No Do Not Disturb column: treated as No. Consent still decides.")
    if "email" in fields: notes.append("Email addresses were read only to tell Free mail from Company domain, then discarded.")
    out, skipped, seen_ids = [], [], set()
    for i, raw in enumerate(rows[:MAX_ROWS], start=2):
        r = {cols[h]: v for h, v in raw.items() if h in cols}
        g = lambda f: ("" if r.get(f) is None else str(r.get(f)).strip())
        lid = g("lead_id") or f"U{i - 1:04d}"
        why = []
        biz = _match(g("business_type"), BUSINESS, {"retail": BUSINESS[0], "shop": BUSINESS[0], "restaurant": BUSINESS[1], "cafe": BUSINESS[1], "clinic": BUSINESS[2], "pharm": BUSINESS[2], "wholesale": BUSINESS[3], "distribut": BUSINESS[3], "manufact": BUSINESS[4], "service": BUSINESS[5]})
        src = _match(g("source"), SOURCES, {"search": SOURCES[0], "social": SOURCES[1], "webinar": SOURCES[2], "organic": SOURCES[3], "website": SOURCES[3], "event": SOURCES[4], "partner": SOURCES[5], "referral": SOURCES[5], "directory": SOURCES[6]})
        emp = _band(g("employees"))
        city = re.sub(r"\s+", " ", g("city")).strip()
        if not g("company"): why.append("company is empty")
        if not biz: why.append(f"business type '{g('business_type')[:25]}' is not one of the six known types")
        if not src: why.append(f"source '{g('source')[:25]}' is not one of the seven known sources")
        if not emp: why.append("size could not be read")
        if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,29}", city): why.append("city must be 2 to 30 letters (nothing else goes to the AI)")
        if lid in seen_ids: lid = f"{lid}-dup{i}"
        if why:
            skipped.append({"row": i, "lead_id": lid, "reason": "; ".join(why)}); continue
        seen_ids.add(lid)
        mob, pc = mask_mobile(g("mobile"))
        if g("phone_check"): pc = "Valid format" if "invalid" not in g("phone_check").lower() else "Invalid format"
        et = _match(g("email_type"), ["Free mail", "Company domain"]) or (("Free mail" if g("email").lower().split("@")[-1] in FREE else "Company domain") if "@" in g("email") else "Free mail")
        try: pages = max(0, int(float(g("pages_viewed") or 0)))
        except ValueError: pages = 0
        try: day = int(float(g("arrived_day") or 0))
        except ValueError: day = 0
        ask = _match(g("asked_for"), ASKED, {"demo": ASKED[0], "call": ASKED[1], "pric": ASKED[2], "download": ASKED[3], "brochure": ASKED[3], "webinar": ASKED[4]}) or "None"
        out.append(RawLead(lead_id=lid[:30], arrived_day=day, source=src, campaign=g("campaign")[:60] or None, company=g("company")[:80], business_type=biz, city=city,
            employees=emp, role=g("role")[:30] or None, email_type=et, mobile_masked=mob, phone_check=pc, gstin_given=("Yes" if len(g("gstin_given")) >= 10 else _yn(g("gstin_given"))),
            consent_email=_yn(g("consent_email")), consent_whatsapp=_yn(g("consent_whatsapp")), consent_call=_yn(g("consent_call")), do_not_disturb=_yn(g("do_not_disturb")),
            asked_for=ask, pages_viewed=pages, last_rep_contact=g("last_rep_contact") or None, visited_pricing_page=_yn(g("visited_pricing_page")),
            attended_webinar=_yn(g("attended_webinar")), form_message=g("form_message")[:500] or None).model_dump())
    if len(rows) > MAX_ROWS: notes.append(f"Only the first {MAX_ROWS} rows were read. Split the file to run the rest.")
    return {"leads": out, "skipped": skipped, "notes": notes, "columns": {h: f for h, f in cols.items()}, "rows_in_file": len(rows)}

TEMPLATE_HEADERS = ["Lead ID", "Source", "Company", "Business type", "City", "Employees (reported)", "Email type", "Mobile (masked)", "Phone check", "GSTIN given",
                    "Consent: email", "Consent: WhatsApp", "Consent: call", "Do Not Disturb", "Asked for", "Pages viewed", "Visited pricing page", "Attended webinar", "Form message"]
TEMPLATE_ROWS = [["T001", "Paid search", "Sharma Traders", "Retail shop", "Pune", "6 to 20", "Free mail", "98XXXX1234", "Valid format", "Yes", "Yes", "Yes", "No", "No", "Demo requested", 12, "Yes", "No", "Need GST billing for 5 users. Please arrange a demo."],
                 ["T002", "Webinar", "Rao Clinic", "Clinic or pharmacy", "Mysuru", "1 to 5", "Free mail", "90XXXX7788", "Valid format", "No", "No", "No", "No", "Yes", "Download", 3, "No", "Yes", "Send brochure."]]

def template_csv() -> str:
    b = io.StringIO(); w = csv.writer(b); w.writerow(TEMPLATE_HEADERS); w.writerows(TEMPLATE_ROWS); return b.getvalue()

def fetch_url(url: str) -> tuple[bytes, str]:
    """Download a CSV/XLSX/JSON from a public https link. Google Sheets links are turned into a CSV export link."""
    u = urllib.parse.urlparse(url.strip())
    if u.scheme != "https" or not u.hostname: raise ValueError("Use a full https:// link.")
    m = re.match(r"https://docs\.google\.com/spreadsheets/d/([\w-]+)", url.strip())
    if m:
        gid = (re.search(r"[#&?]gid=(\d+)", url) or [None, "0"])[1]
        url = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv&gid={gid}"
    host = urllib.parse.urlparse(url).hostname
    for info in socket.getaddrinfo(host, 443):          # no internal addresses
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved: raise ValueError("That address is not allowed.")
    req = urllib.request.Request(url, headers={"User-Agent": "lekha-lead-import"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(MAX_BYTES + 1)
    except Exception as e:
        raise ValueError("Could not open the link (" + type(e).__name__ + "). For Google Sheets, set sharing to 'Anyone with the link can view'.")
    if data[:15].lower().startswith((b"<!doctype html", b"<html")): raise ValueError("The link opened a web page, not a file. For Google Sheets, set sharing to 'Anyone with the link can view'.")
    return data, urllib.parse.urlparse(url).path
