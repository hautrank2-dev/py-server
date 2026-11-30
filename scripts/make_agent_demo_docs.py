"""Sinh bộ tài liệu demo RAG của công ty hư cấu HauWorks (pdf, docx, xlsx — tiếng Anh).

Mọi ngày tháng (commit, bug, nghỉ phép) tính lùi từ "hôm nay", để câu hỏi kiểu
"how many people committed yesterday?" luôn có đáp án. Sinh lại ngay trước buổi demo,
hoặc đặt AGENT_TODAY trong py-server/.env bằng đúng ngày đã dùng để sinh.

Cần thêm fpdf2 (không nằm trong requirements.txt vì server không dùng):
    pip install fpdf2
    python scripts/make_agent_demo_docs.py samples/agent-demo/docs [YYYY-MM-DD]

Xem kịch bản câu hỏi ở samples/agent-demo/README.md.
"""
import random
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import docx
from docx.shared import Pt
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "samples/agent-demo/docs")
TODAY = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date.today()
YESTERDAY = TODAY - timedelta(days=1)
THIS_MONDAY = TODAY - timedelta(days=TODAY.weekday())
LAST_MONDAY = THIS_MONDAY - timedelta(days=7)
LAST_WEEK = [LAST_MONDAY + timedelta(days=i) for i in range(5)]  # thứ 2 – thứ 6
YEAR = TODAY.year

COMPANY = "HauWorks"
DOMAIN = "hauworks.example"
DISCLAIMER = (
    f"{COMPANY} is a fictional company. This document was written for a RAG demo "
    "and does not describe any real organization or person."
)

# (name, team, role)
PEOPLE = [
    ("Alice Nguyen", "Engineering", "Engineering Manager"),
    ("Ben Carter", "Engineering", "Senior Backend Engineer"),
    ("Chloe Tran", "Engineering", "Frontend Engineer"),
    ("Daniel Kim", "Engineering", "Mobile Engineer"),
    ("Emma Lopez", "Engineering", "Backend Engineer"),
    ("Farid Haddad", "Engineering", "Senior Frontend Engineer"),
    ("Grace Liu", "Engineering", "Search Engineer"),
    ("Hugo Martin", "Engineering", "Backend Engineer"),
    ("Isabel Rossi", "Product", "Product Manager"),
    ("Jack O'Neill", "Product", "Product Designer"),
    ("Kara Singh", "Customer Support", "Support Lead"),
    ("Liam Brooks", "Customer Support", "Support Specialist"),
    ("Mia Johnson", "Sales", "Account Executive"),
    ("Noah Weber", "Sales", "Sales Manager"),
    ("Olivia Park", "People", "Head of People"),
    ("Peter Novak", "Finance", "Finance Director"),
    ("Quinn Adams", "IT and Security", "DevOps Engineer"),
    ("Rosa Diaz", "IT and Security", "Security Engineer"),
    ("Sam Turner", "Operations", "Office Manager"),
    ("Tara Okafor", "Operations", "Operations Analyst"),
]
TEAM = {name: team for name, team, _ in PEOPLE}
COMMITTERS = [
    "Alice Nguyen", "Ben Carter", "Chloe Tran", "Daniel Kim", "Emma Lopez",
    "Farid Haddad", "Grace Liu", "Hugo Martin", "Jack O'Neill", "Quinn Adams",
]
REPOS = {
    "hauworks-api": ["Ben Carter", "Emma Lopez", "Hugo Martin", "Grace Liu", "Alice Nguyen"],
    "hauworks-web": ["Chloe Tran", "Farid Haddad", "Jack O'Neill", "Alice Nguyen"],
    "hauworks-mobile": ["Daniel Kim", "Chloe Tran"],
    "hauworks-infra": ["Quinn Adams", "Ben Carter"],
}


def d(offset: int) -> date:
    """Ngày cách hôm nay `offset` ngày (âm = quá khứ)."""
    return TODAY + timedelta(days=offset)


def long_date(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


# ======================================================================
# Nghỉ phép — dựng trước vì commit phải tránh người đang nghỉ
# ======================================================================

# (employee, type, start, end, status, approver, note)
LEAVE_REQUESTS = [
    ("Ben Carter", "PTO", LAST_WEEK[0], LAST_WEEK[2], "Approved", "Alice Nguyen", "Family trip"),
    ("Mia Johnson", "PTO", LAST_WEEK[0], LAST_WEEK[4], "Approved", "Noah Weber", "Vacation"),
    ("Kara Singh", "Sick", LAST_WEEK[0], LAST_WEEK[1], "Approved", "Olivia Park", "Flu"),
    ("Hugo Martin", "Bereavement", LAST_WEEK[1], LAST_WEEK[2], "Approved", "Alice Nguyen", ""),
    ("Olivia Park", "Volunteering", LAST_WEEK[2], LAST_WEEK[2], "Approved", "Olivia Park", "Food bank"),
    ("Grace Liu", "Sick", LAST_WEEK[3], LAST_WEEK[3], "Approved", "Alice Nguyen", "Doctor appointment"),
    ("Noah Weber", "PTO", LAST_WEEK[3], LAST_WEEK[4], "Approved", "Olivia Park", "Long weekend"),
    ("Tara Okafor", "PTO", LAST_WEEK[4], LAST_WEEK[4], "Approved", "Sam Turner", "Moving house"),
    ("Peter Novak", "Parental", d(-22), d(-22) + timedelta(weeks=16), "Approved", "Olivia Park", "Primary caregiver, 16 weeks"),
    ("Chloe Tran", "PTO", d(-17), d(-15), "Approved", "Alice Nguyen", ""),
    ("Liam Brooks", "Sick", d(-12), d(-12), "Approved", "Kara Singh", ""),
    ("Sam Turner", "PTO", d(-10), d(-9), "Approved", "Olivia Park", ""),
    ("Daniel Kim", "PTO", d(3), d(7), "Approved", "Alice Nguyen", "Conference plus vacation"),
    ("Isabel Rossi", "PTO", d(10), d(14), "Pending", "Alice Nguyen", "End-of-year holiday"),
    ("Farid Haddad", "PTO", d(8), d(9), "Declined", "Alice Nguyen", "Overlaps with release freeze"),
    ("Rosa Diaz", "Sick", TODAY, TODAY, "Approved", "Quinn Adams", "Reported this morning"),
]


def working_days(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


ON_LEAVE: dict[date, set[str]] = defaultdict(set)
for _name, _type, _start, _end, _status, *_ in LEAVE_REQUESTS:
    if _status == "Approved":
        for _day in working_days(_start, _end):
            ON_LEAVE[_day].add(_name)


# ======================================================================
# Git history
# ======================================================================

# Bug: id, title, error code, component/repo, severity, status, reported offset, reporter,
# assignee, resolved offset (None = chưa xong), description, steps, root cause, resolution
BUGS = [
    ("HW-231", "Checkout times out with error PAY-502", "PAY-502", "hauworks-api", "Critical", "Resolved",
     -9, "Kara Singh", "Ben Carter", -1,
     "Customers paying by card saw a spinner for about 60 seconds and then the error "
     "PAY-502 Payment gateway timeout. Around 4% of checkouts failed during peak hours "
     "(18:00-21:00). Support received 37 tickets about it.",
     "Add 3 or more items to the cart, pay by card during peak hours, wait on the payment step.",
     "The payment client retried failed gateway calls without a timeout. Slow gateway "
     "responses kept database connections open until the connection pool (size 20) was "
     "exhausted, so new checkouts could not start.",
     "Ben Carter shipped a hotfix on a Sunday: a 10-second timeout per gateway call, at most "
     "2 retries with backoff, and the pool size raised to 50. Released in api v4.18.1. "
     "Failed checkouts dropped to 0.1%. A follow-up task HW-253 adds a circuit breaker."),
    ("HW-234", "Login loop after token refresh on Safari (AUTH-401)", "AUTH-401", "hauworks-web", "High", "In progress",
     -6, "Liam Brooks", "Chloe Tran", None,
     "Some Safari users are sent back to the login page every few minutes. The browser "
     "console shows AUTH-401 Refresh token rejected.",
     "Log in with Safari 18, keep the tab open for 15 minutes, then click any link.",
     "Safari blocks the third-party cookie used by the refresh endpoint on the auth subdomain.",
     "Chloe Tran is moving the refresh endpoint to the same domain as the web app. The fix is "
     "in code review and is expected in web v7.3.0. Workaround: disable Prevent cross-site "
     "tracking in Safari settings."),
    ("HW-236", "Android 15 app crashes when opening the camera", "MOB-CAM-11", "hauworks-mobile", "High", "Resolved",
     -11, "Kara Singh", "Daniel Kim", -4,
     "The Android app closed immediately when users tapped Scan receipt on Android 15 devices.",
     "On an Android 15 phone, open Expenses, tap Scan receipt.",
     "Android 15 changed the camera permission flow; the app did not handle the new partial access result.",
     "Daniel Kim updated the camera library and added handling for partial permission. "
     "Released in mobile v2.9.4."),
    ("HW-238", "Search returns duplicate results", "", "hauworks-api", "Medium", "Open",
     -5, "Isabel Rossi", "Grace Liu", None,
     "Searching for a project name sometimes lists the same project twice.",
     "Search for a project that was renamed in the last 24 hours.",
     "Suspected: the search index keeps the old document after a rename until the nightly rebuild.",
     "Not started. Grace Liu plans to delete the old document on rename. Target: next sprint."),
    ("HW-240", "Invoice PDF shows the wrong currency symbol for VND", "", "hauworks-api", "Medium", "Resolved",
     -8, "Mia Johnson", "Emma Lopez", -3,
     "Invoices for Vietnamese customers showed the dollar sign instead of the dong symbol.",
     "Create an invoice for a customer whose currency is VND and download the PDF.",
     "The PDF template used a hard-coded symbol map that did not include VND.",
     "Emma Lopez switched the template to the shared currency formatter. Released in api v4.18.0."),
    ("HW-241", "Dashboard loads slowly for large accounts", "", "hauworks-web", "High", "In progress",
     -13, "Noah Weber", "Farid Haddad", None,
     "Accounts with more than 10,000 projects wait 12 to 15 seconds for the dashboard.",
     "Log in as a large demo account and open the dashboard.",
     "The dashboard loads every project at once and renders them all.",
     "Farid Haddad is adding pagination and a summary endpoint. First part merged; load time "
     "is down to 4 seconds. Remaining work: virtualized list."),
    ("HW-243", "Password reset email not sent to addresses with a plus sign", "", "hauworks-api", "Medium", "Resolved",
     -15, "Liam Brooks", "Hugo Martin", -8,
     "Users with email addresses like name+tag@example.com never received the reset email.",
     "Request a password reset for an address containing a plus sign.",
     "The email address was URL-encoded twice, turning + into a space.",
     "Hugo Martin removed the second encoding and added a test. Released in api v4.17.2."),
    ("HW-245", "Nightly backup fails with error DB-1205", "DB-1205", "hauworks-infra", "Critical", "Resolved",
     -4, "Quinn Adams", "Quinn Adams", -2,
     "The nightly database backup failed two nights in a row with DB-1205 No space left on device.",
     "Check the backup job logs in the infrastructure dashboard.",
     "Old backup snapshots were never deleted because the retention job had been disabled "
     "during a migration.",
     "Quinn Adams re-enabled the retention job (keep 30 daily and 12 monthly backups), freed "
     "1.8 TB and added a disk usage alert at 80%. Backups have succeeded since."),
    ("HW-247", "Dark mode text unreadable on the settings page", "", "hauworks-web", "Low", "Open",
     -3, "Jack O'Neill", "Jack O'Neill", None,
     "Labels on the settings page are dark grey on a dark background in dark mode.",
     "Enable dark mode and open Settings.",
     "The settings page uses hard-coded colours instead of theme tokens.",
     "Not started. Low priority; planned with the next design update."),
    ("HW-248", "CSV export cuts off after 65,535 rows", "", "hauworks-api", "Medium", "Won't fix",
     -20, "Tara Okafor", "Emma Lopez", -14,
     "Exports with more than 65,535 rows were truncated.",
     "Export a report with more than 65,535 rows.",
     "A legacy spreadsheet library with an old row limit.",
     "Won't fix: the CSV export is being replaced by the new XLSX export, which has no such limit."),
    ("HW-249", "Webhook retries blocked by the rate limiter (WEBHOOK-429)", "WEBHOOK-429", "hauworks-api", "High", "Open",
     -1, "Kara Singh", "Ben Carter", None,
     "Partners report that legitimate webhook retries are rejected with WEBHOOK-429 Too many requests.",
     "Send more than 100 webhook deliveries to one endpoint within a minute.",
     "Under investigation. The limiter counts retries as new requests.",
     "Reported yesterday. Ben Carter will look at it after the PAY-502 follow-up."),
    ("HW-252", "Meetings shifted by one hour after the daylight saving change", "", "hauworks-web", "Medium", "Resolved",
     -10, "Sam Turner", "Chloe Tran", -5,
     "Recurring meetings created before the daylight saving change showed one hour late.",
     "Create a recurring meeting before the change and open it after.",
     "Times were stored as UTC offsets instead of time zone names.",
     "Chloe Tran stored the IANA time zone with each meeting and migrated existing meetings. "
     "Released in web v7.2.1."),
]

# Commit gắn với bug: (offset, time, author, repo, message, issue)
FIXED_COMMITS = [
    (-14, "10:12", "Emma Lopez", "hauworks-api", "docs: mark CSV export as deprecated", "HW-248"),
    (-8, "16:40", "Hugo Martin", "hauworks-api", "fix(auth): do not double-encode email in reset link", "HW-243"),
    (-8, "17:05", "Hugo Martin", "hauworks-api", "test(auth): reset email for addresses with plus sign", "HW-243"),
    (-9, "11:20", "Farid Haddad", "hauworks-web", "perf(dashboard): paginate project list", "HW-241"),
    (-6, "15:02", "Daniel Kim", "hauworks-mobile", "chore(deps): bump camera library to 5.2", "HW-236"),
    (-4, "14:48", "Daniel Kim", "hauworks-mobile", "fix(camera): handle partial photo permission on Android 15", "HW-236"),
    (-5, "13:30", "Chloe Tran", "hauworks-web", "fix(calendar): store IANA time zone for recurring meetings", "HW-252"),
    (-5, "18:10", "Chloe Tran", "hauworks-web", "chore(db): migrate meeting time zones", "HW-252"),
    (-3, "10:05", "Emma Lopez", "hauworks-api", "fix(invoice): use shared currency formatter for PDF", "HW-240"),
    (-3, "09:15", "Quinn Adams", "hauworks-infra", "fix(backup): re-enable snapshot retention job", "HW-245"),
    (-2, "11:40", "Quinn Adams", "hauworks-infra", "feat(monitoring): alert when disk usage exceeds 80%", "HW-245"),
    (-2, "16:22", "Chloe Tran", "hauworks-web", "wip(auth): move token refresh to same-site endpoint", "HW-234"),
    (-1, "09:48", "Ben Carter", "hauworks-api", "fix(payments): add 10s timeout to gateway calls", "HW-231"),
    (-1, "10:31", "Ben Carter", "hauworks-api", "fix(payments): limit retries to 2 with backoff", "HW-231"),
    (-1, "11:02", "Quinn Adams", "hauworks-infra", "chore(db): raise API connection pool to 50", "HW-231"),
    (-1, "12:15", "Alice Nguyen", "hauworks-api", "release: api v4.18.1 hotfix", "HW-231"),
    (-1, "15:30", "Farid Haddad", "hauworks-web", "perf(dashboard): add summary endpoint client", "HW-241"),
]

ROUTINE = [
    "feat({area}): add {thing}", "fix({area}): handle empty {thing}", "refactor({area}): simplify {thing}",
    "test({area}): cover {thing}", "chore(deps): update {thing}", "docs({area}): explain {thing}",
    "perf({area}): cache {thing}", "style({area}): tidy {thing}",
]
AREAS = ["projects", "billing", "search", "settings", "reports", "notifications", "auth", "ui"]
THINGS = ["filters", "pagination", "error messages", "date picker", "export button", "audit log",
          "retry logic", "loading state", "permissions check", "email template", "API client",
          "form validation"]


def build_commits() -> list[dict]:
    rng = random.Random(42)
    commits = []
    for offset, time, author, repo, message, issue in FIXED_COMMITS:
        commits.append(dict(day=d(offset), time=time, author=author, repo=repo, message=message, issue=issue))
    for offset in range(-28, 0):
        day = d(offset)
        weekend = day.weekday() >= 5
        if weekend:
            continue  # cuối tuần chỉ có commit cố định (hotfix)
        available = [a for a in COMMITTERS if a not in ON_LEAVE[day]]
        for author in rng.sample(available, k=min(len(available), rng.randint(4, 8))):
            repo = rng.choice([r for r, people in REPOS.items() if author in people])
            for _ in range(rng.randint(1, 3)):
                message = rng.choice(ROUTINE).format(area=rng.choice(AREAS), thing=rng.choice(THINGS))
                time = f"{rng.randint(9, 18):02d}:{rng.randint(0, 59):02d}"
                commits.append(dict(day=day, time=time, author=author, repo=repo, message=message, issue=""))
    rng2 = random.Random(7)
    for c in commits:
        c["hash"] = "%07x" % rng2.getrandbits(28)
        c["added"] = rng2.randint(3, 240)
        c["deleted"] = rng2.randint(0, 120)
        c["files"] = rng2.randint(1, 9)
    commits.sort(key=lambda c: (c["day"], c["time"]))
    return commits


COMMITS = build_commits()


def weekly() -> list[tuple[date, date, list[dict]]]:
    """4 tuần gần nhất (thứ 2 – chủ nhật), tuần vừa rồi đứng đầu."""
    weeks = []
    for week in range(4):
        start = THIS_MONDAY - timedelta(days=7 * (week + 1))
        end = start + timedelta(days=6)
        weeks.append((start, end, [c for c in COMMITS if start <= c["day"] <= end]))
    return weeks


def daily_summary() -> list[dict]:
    rows = []
    for offset in range(-28, 0):
        day = d(offset)
        today_commits = [c for c in COMMITS if c["day"] == day]
        authors = sorted({c["author"] for c in today_commits})
        issues = sorted({c["issue"] for c in today_commits if c["issue"]})
        rows.append(dict(day=day, commits=len(today_commits), authors=authors, issues=issues))
    return rows


# ======================================================================
# Writers
# ======================================================================

class Pdf(FPDF):
    title_text = ""

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.cell(0, 10, f"{self.title_text} - page {self.page_no()}", align="C")


def write_pdf(path: Path, title: str, meta: str, sections: list, breaks: set[int]) -> Path:
    pdf = Pdf()
    pdf.title_text = title
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.set_margins(20, 20, 20)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 9, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for line in (meta, DISCLAIMER):
        pdf.multi_cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    for i, (heading, code, paragraphs) in enumerate(sections):
        if i in breaks:
            pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.multi_cell(0, 8, heading, new_x="LMARGIN", new_y="NEXT")
        if code:
            pdf.set_font("Helvetica", "I", 9)
            pdf.multi_cell(0, 6, f"Policy code: {code}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)
        pdf.set_font("Helvetica", "", 11)
        for paragraph in paragraphs:
            pdf.multi_cell(0, 6, paragraph, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2.5)
        pdf.ln(2)
    pdf.output(str(path))
    return path


def new_docx(title: str, meta: str):
    document = docx.Document()
    document.styles["Normal"].font.size = Pt(11)
    document.add_heading(title, 0)
    document.add_paragraph(meta)
    document.add_paragraph(DISCLAIMER)
    return document


def add_sections(document, sections):
    for heading, paragraphs in sections:
        document.add_heading(heading, 1)
        for paragraph in paragraphs:
            document.add_paragraph(paragraph)


def add_table(document, headers, rows):
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, headers):
        cell.text = text
    for row in rows:
        for cell, value in zip(table.add_row().cells, row):
            cell.text = str(value)


def write_xlsx(path: Path, sheets: dict, extra=None) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    for name, (headers, rows) in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        for column in ws.columns:
            width = min(60, max(len(str(c.value or "")) for c in column) + 2)
            ws.column_dimensions[column[0].column_letter].width = width
    if extra:
        extra(wb)
    about = wb.create_sheet("About")
    about.append([path.stem.replace("-", " ").title()])
    about.append([f"Generated on {TODAY.isoformat()}. {DISCLAIMER}"])
    wb.save(path)
    return path


# ======================================================================
# 1. Employee handbook (PDF, ~9 trang)
# ======================================================================

def make_handbook():
    sections = [
        ("1. About HauWorks", None, [
            f"{COMPANY} builds project management and billing software for small and "
            "medium-sized agencies. The company was founded in 2015 and today has about "
            "140 employees in four offices: Ho Chi Minh City (headquarters), Singapore, "
            "Berlin and New York, plus fully remote employees in 11 countries.",
            "Our values are: Ship small, ship often. Write it down. Assume good intent. "
            "Customers first, always. These values guide how we make decisions when this "
            "handbook does not cover a situation.",
            "This handbook applies to every employee. If a local law or your employment "
            "contract gives you more rights than this handbook, the law or the contract "
            "applies. Questions about the handbook go to the People Team.",
        ]),
        ("2. Onboarding", "POL-HR-002", [
            "Every new employee gets an onboarding buddy from another team for the first "
            "8 weeks. Your buddy helps with tools, introductions and the unwritten rules.",
            "In your first week you complete the security training, set up multi-factor "
            "authentication, meet your manager every day and attend the Monday welcome "
            "session run by the People Team.",
            "Your laptop is shipped to you or prepared at the office before your first day. "
            "Accounts are created by IT on the working day before you start.",
            "Your manager holds check-in conversations after 30, 60 and 90 days. The "
            "probation period is 2 months for all roles; it can be extended once by 1 "
            "month with written reasons.",
        ]),
        ("3. Working hours", "POL-HR-008", [
            f"{COMPANY} uses flexible working hours. Every employee is expected to be "
            "available during core hours, from 10:00 to 15:00 in their local time zone, "
            "Monday to Friday.",
            "Outside core hours you organise your day as you like, as long as you work a "
            "total of 40 hours per week. Customer Support staff follow the shift schedule "
            "published by the Support Lead instead of core hours.",
            "Overtime must be approved by your manager in advance. Approved overtime is "
            "compensated with time off in lieu at a rate of 1.5 hours for every hour "
            "worked. Time off in lieu must be used within 3 months.",
            "Engineers on the on-call rotation receive 50 USD for each weekend day on call "
            "and 1 day of time off in lieu for each night incident longer than 2 hours.",
        ]),
        ("4. Remote work", "POL-HR-021", [
            "Office-based employees may work remotely up to 3 days per week. Tuesday is "
            "our team day: everyone attached to an office is expected on site every "
            "Tuesday unless they are travelling or on leave.",
            "Fully remote roles are marked as such in the employment contract. Fully "
            "remote employees receive the home office stipend described in the Expense "
            "Policy and are invited to the company offsite once a year.",
            "Working from another country for more than 30 days in a calendar year "
            "requires written approval from the People Team, because it can create tax "
            "and legal obligations for the company.",
            "While working remotely you must be reachable on the company chat during core "
            "hours and you must use the company VPN when accessing internal systems.",
        ]),
        ("5. Time off", "POL-HR-014", [
            "Paid Time Off (PTO) covers vacation and personal days. Full-time employees "
            "receive 20 days of PTO per calendar year. PTO accrues at 1.67 days per month, "
            "starting on your first day of employment. Part-time employees receive PTO in "
            "proportion to their contracted hours.",
            "After 3 years of service you receive 2 extra PTO days per year, and after 5 "
            "years 5 extra days per year.",
            "You may carry over up to 5 unused PTO days into the next year. Carried-over "
            "days expire on March 31 if they are not used. PTO is not paid out in cash, "
            "except where local law requires it when employment ends.",
            "Requests for more than 3 consecutive PTO days must be submitted in the HR "
            "portal at least 2 weeks in advance. Shorter requests need 2 working days of "
            "notice. Your manager approves or declines within 3 working days. Requests can "
            "be declined during a release freeze (the last two weeks of December).",
            "Sick leave is separate from PTO and does not reduce your PTO balance. "
            "Employees receive 10 paid sick days per year. Tell your manager before 10:00 "
            "on the first sick day. A doctor's note is required from the 4th consecutive "
            "sick day. Sick days do not carry over.",
            "Parental leave: the primary caregiver receives 16 weeks of fully paid leave "
            "and the secondary caregiver receives 6 weeks of fully paid leave. Parental "
            "leave can be taken within 12 months of the birth or adoption.",
            "Bereavement leave: up to 5 paid days for the loss of an immediate family "
            "member and 2 paid days for other relatives.",
            "Volunteering: every employee may take 2 paid volunteering days per year for "
            "registered charities.",
            "Unpaid leave of up to 3 months can be agreed with your manager and the People "
            "Team. After 5 years of service you may take a paid sabbatical of 4 weeks.",
            "Public holidays depend on your office location and are listed in the "
            "spreadsheet HauWorks Travel and Holidays. Public holidays are not counted as "
            "PTO. The daily absence overview is kept in the HauWorks Leave Records workbook.",
        ]),
        ("6. Pay and benefits", "POL-HR-040", [
            "Salaries are paid monthly on the 25th. If the 25th is a weekend or public "
            "holiday, salaries are paid on the previous working day.",
            "Salary bands are reviewed every April. Individual raises are based on the "
            "performance review and the market data for the role and location.",
            "Health insurance covers the employee and their children. Partners can be "
            "added at 50% of the premium. The company matches pension contributions up to "
            "5% of the base salary.",
            "Wellbeing allowance: 50 USD per month for a gym, sports club or mental health "
            "app. Every employee also has free access to an external counselling service.",
        ]),
        ("7. Performance reviews and growth", "POL-HR-045", [
            "Performance reviews happen twice a year, in April and October. Each review "
            "has a self-assessment, feedback from 2 or 3 peers and a conversation with "
            "your manager.",
            "Ratings are: Exceeds expectations, Meets expectations, Partially meets "
            "expectations. Promotions are decided in the April cycle only.",
            "Every employee has a learning budget of 1,200 USD per year and 3 paid "
            "learning days per year for courses or conferences.",
            "Internal moves to another team are encouraged after 12 months in a role. Talk "
            "to your manager and the hiring manager of the new team.",
        ]),
        ("8. Code of conduct", "POL-HR-030", [
            "We treat everyone with respect. Harassment and discrimination of any kind are "
            "not tolerated and lead to disciplinary action, up to dismissal.",
            "You may accept gifts from customers or suppliers worth up to 50 USD. Anything "
            "more valuable must be declined or reported to your manager.",
            "Report conflicts of interest, such as a family member working for a supplier, "
            "to the People Team. Reports can also be made anonymously through the ethics "
            f"hotline at ethics@{DOMAIN}.",
            "Smoking and vaping are not allowed anywhere inside our offices, including "
            "balconies, stairwells and the rooftop terrace. Smoking is allowed only in the "
            "designated area in the ground-floor courtyard.",
            "Dogs are welcome in the office on Fridays only, if they are house-trained and "
            "stay with their owner. Cats and other pets are not allowed in the office.",
            "Visitors must be registered at reception and wear a visitor badge at all "
            "times. Visitors may use the guest Wi-Fi network only.",
            "Meeting rooms can be booked for a maximum of 2 hours at a time. Phone booths "
            "are first come, first served and should not be used for more than 45 minutes.",
        ]),
        ("9. Leaving HauWorks", "POL-HR-060", [
            "The notice period is 1 month for employees with less than 2 years of service "
            "and 2 months for everyone else, unless your contract says otherwise.",
            "Return your laptop, badge and any other equipment within 5 working days after "
            "your last day. IT sends a prepaid shipping box to remote employees.",
            "Unused PTO is handled according to local law. Unused learning budget and "
            "wellbeing allowance are not paid out.",
            "Every leaver is offered an exit interview with the People Team. Feedback is "
            "anonymised before it is shared with management.",
        ]),
        ("10. Contacts", None, [
            f"People Team: people@{DOMAIN}. IT Help Desk: it-help@{DOMAIN}. Finance: "
            f"finance@{DOMAIN}. Security incidents: security@{DOMAIN}, available 24/7.",
        ]),
    ]
    return write_pdf(
        OUT / "hauworks-employee-handbook.pdf",
        f"{COMPANY} Employee Handbook",
        f"Version 4.0, effective January 1, {YEAR}. Owner: People Team.",
        sections,
        breaks={1, 3, 4, 5, 6, 7, 8},
    )


# ======================================================================
# 2. Expense policy (DOCX)
# ======================================================================

def make_expense_policy():
    document = new_docx(
        f"{COMPANY} Expense Policy",
        f"Policy code: POL-FIN-003. Version 3.0, effective February 1, {YEAR}. Owner: Finance Team.",
    )
    add_sections(document, [
        ("1. General rules", [
            "Spend company money as if it were your own. Expenses must be necessary for "
            "your work, reasonable in cost and supported by a receipt.",
            "Submit every expense in the Ledgerly expense app within 30 days of the "
            "purchase. Expenses submitted later than 90 days are not reimbursed.",
            "A receipt is required for any single expense above 25 USD. For smaller "
            "amounts a short description is enough.",
            "Reimbursements are paid with the next monthly payroll after approval. "
            "Expenses in other currencies are converted at the rate on the day of purchase.",
        ]),
        ("2. Approval limits", [
            "Your direct manager approves expenses up to 1,000 USD. Expenses between "
            "1,000 USD and 5,000 USD also need approval from the Finance Director. "
            "Anything above 5,000 USD must be approved by the CFO before you buy.",
            "You cannot approve your own expenses. When a manager is on leave, their "
            "manager approves instead.",
        ]),
        ("3. Corporate cards", [
            "Employees who travel more than 4 times a year can request a corporate card. "
            "The monthly limit is 3,000 USD. Personal purchases on the corporate card are "
            "not allowed; if it happens by mistake, report it within 5 days and repay it.",
            "Lost corporate cards must be reported to Finance and the card issuer the same day.",
        ]),
        ("4. Travel", [
            "Book flights and hotels through the company travel portal. Flights shorter "
            "than 6 hours must be economy class. For flights of 6 hours or more you may "
            "book premium economy. Business class requires CFO approval. First class is "
            "never reimbursed.",
            "Hotel costs are capped per night depending on the city; see the sheet Hotel "
            "caps in the spreadsheet HauWorks Travel and Holidays. Meals while travelling "
            "are covered by a daily per diem listed in the same spreadsheet; you do not "
            "need meal receipts when you claim the per diem.",
            "Using your own car for business travel is reimbursed at 0.65 USD per mile. "
            "Parking is reimbursed with a receipt. Taxis and ride-hailing are allowed when "
            "public transport is not practical or after 21:00.",
            "Travel insurance is provided by the company for every business trip. Do not "
            "buy insurance separately.",
        ]),
        ("5. Client entertainment and events", [
            "Client meals must be approved in advance by your manager. The limit is 80 USD "
            "per person including drinks and tips. List every attendee in the expense report.",
            "Team events are paid from the team budget of 40 USD per person per quarter, "
            "not through personal expenses.",
            "Conference tickets come from your learning budget. Travel to a conference "
            "where you are a speaker is paid by the company and does not use your learning budget.",
        ]),
        ("6. Home office and equipment", [
            "Laptops, monitors and phones are provided by IT and are not bought through "
            "expenses. The standard equipment per role is listed in the sheet Equipment budget.",
            "Fully remote employees receive a one-time home office stipend of 500 USD for "
            "a desk, chair or lighting, and a monthly internet allowance of 40 USD. "
            "Office-based employees who work remotely part of the week do not receive the stipend.",
            "Every employee has a learning budget of 1,200 USD per year for courses, books "
            "and conferences. Unused learning budget does not carry over.",
        ]),
        ("7. Audits", [
            "Finance reviews a random 10% of expense reports every month. Missing receipts "
            "must be provided within 10 working days, otherwise the amount is deducted "
            "from the next salary.",
            "Repeated or intentional policy violations are handled under the code of conduct.",
        ]),
    ])
    document.add_heading("8. What is not reimbursed", 1)
    document.add_paragraph("The following costs are never reimbursed:")
    add_table(document, ["Item", "Notes"], [
        ("Alcohol", "Except at a client dinner approved in advance by your manager"),
        ("Traffic and parking fines", "Fines are the personal responsibility of the driver"),
        ("First class flights", "No exceptions"),
        ("Personal entertainment", "Movies, minibar, spa and gym fees during travel"),
        ("Lost or stolen personal items", "Report company equipment losses to IT instead"),
        ("Gifts for colleagues", "Team celebrations are paid from the team budget"),
        ("Upgrades", "Seat, room or car upgrades paid for personal comfort"),
        ("Late payment fees", "Pay corporate card statements on time"),
    ])
    document.add_heading("9. Questions", 1)
    document.add_paragraph(f"Contact the Finance Team at finance@{DOMAIN}.")
    path = OUT / "hauworks-expense-policy.docx"
    document.save(path)
    return path


# ======================================================================
# 3. IT and security policy (DOCX)
# ======================================================================

def make_security_policy():
    document = new_docx(
        f"{COMPANY} IT and Security Policy",
        f"Policy code: SEC-007. Version 2.1, effective March 1, {YEAR}. Owner: Security Team.",
    )
    add_sections(document, [
        ("1. Accounts and passwords", [
            "Passwords must be at least 14 characters long. Use the company password "
            "manager to generate and store them. Never reuse a work password on another website.",
            "Multi-factor authentication (MFA) is mandatory for every company account. Use "
            "the authenticator app or a hardware security key; SMS codes are not accepted.",
            "Never share your password, not even with the IT Help Desk. IT staff will never ask for it.",
            "Accounts are disabled after 45 days without a login and deleted after 90 days.",
        ]),
        ("2. Devices", [
            "Company laptops must have full-disk encryption enabled and must install "
            "security updates within 7 days of release.",
            "Personal phones may be used for company email and chat only if they are "
            "enrolled in device management. Personal laptops must not be used to access customer data.",
            "USB storage devices are blocked on company laptops. Share files through the "
            "company cloud drive instead.",
            "Lock your screen whenever you leave your device. Screens lock automatically after 5 minutes.",
        ]),
        ("3. Access requests", [
            "Request access to systems through the IT portal. Access to production systems "
            "requires approval from the system owner and expires after 30 days unless renewed.",
            "Access to systems with confidential data is reviewed every quarter by the system owner.",
        ]),
        ("4. Lost or stolen devices", [
            f"If a company laptop or phone is lost or stolen, report it to security@{DOMAIN} "
            "within 1 hour, even outside working hours. The Security Team will lock and "
            "wipe the device remotely.",
            "You will not be charged for a lost device if you report it on time. A "
            "replacement laptop is shipped within 2 working days.",
        ]),
        ("5. Travelling with devices", [
            "When travelling abroad, take only the devices you need. Use the company VPN "
            "on hotel and airport Wi-Fi.",
            "Some countries require a travel laptop with no customer data; ask IT at least "
            "2 weeks before the trip.",
        ]),
        ("6. Phishing and incidents", [
            "Report suspicious emails with the Report Phishing button in your mail client. "
            "Do not forward them to colleagues.",
            f"Any suspected security incident, such as a leaked password or data sent to "
            f"the wrong person, must be reported immediately to security@{DOMAIN}. "
            "Reporting a mistake quickly is never punished.",
        ]),
        ("7. Data classification", [
            "Public data may be shared with anyone. Internal data may be shared with "
            "employees only. Confidential data, including customer data and salaries, may "
            "be shared only with people who need it for their work.",
            "Confidential data must never be pasted into public AI tools. Use the company "
            "AI assistant, which does not keep or train on your data.",
        ]),
        ("8. Backups", [
            "Production databases are backed up every night. Backups are kept for 30 days "
            "(daily) and 12 months (monthly) and are tested by restoring one backup every month.",
        ]),
        ("9. Clean desk", [
            "Do not leave printed confidential documents on your desk. Use the locked "
            "shredding bins in every office.",
        ]),
    ])
    document.add_heading("10. Incident severity levels", 1)
    add_table(document, ["Level", "Example", "Response time"], [
        ("SEV-1", "Customer data exposed, production down", "15 minutes, 24/7"),
        ("SEV-2", "Major feature broken for many customers", "1 hour, 24/7"),
        ("SEV-3", "Minor feature broken, workaround exists", "Next working day"),
        ("SEV-4", "Cosmetic issue", "Planned in a sprint"),
    ])
    path = OUT / "hauworks-it-security-policy.docx"
    document.save(path)
    return path


# ======================================================================
# 4. Travel and holidays (XLSX)
# ======================================================================

def make_travel():
    return write_xlsx(OUT / f"hauworks-travel-and-holidays-{YEAR}.xlsx", {
        "Hotel caps": (
            ["City", "Country", "Nightly cap (USD)", "Notes"],
            [
                ["New York", "United States", 320, "Includes taxes"],
                ["San Francisco", "United States", 300, "Includes taxes"],
                ["London", "United Kingdom", 280, ""],
                ["Berlin", "Germany", 190, ""],
                ["Paris", "France", 230, ""],
                ["Tokyo", "Japan", 250, ""],
                ["Singapore", "Singapore", 240, ""],
                ["Bangkok", "Thailand", 140, ""],
                ["Ho Chi Minh City", "Vietnam", 130, "Breakfast usually included"],
                ["Hanoi", "Vietnam", 120, "Breakfast usually included"],
                ["Any other city", "", 180, "Ask Finance for exceptions"],
            ],
        ),
        "Per diem": (
            ["City", "Meals per day (USD)", "Incidentals per day (USD)"],
            [
                ["New York", 85, 15], ["San Francisco", 80, 15], ["London", 75, 10],
                ["Berlin", 60, 10], ["Paris", 70, 10], ["Tokyo", 70, 10],
                ["Singapore", 65, 10], ["Bangkok", 40, 5], ["Ho Chi Minh City", 40, 5],
                ["Hanoi", 35, 5], ["Any other city", 55, 10],
            ],
        ),
        f"Public holidays {YEAR}": (
            ["Date", "Holiday", "Offices"],
            [
                [f"{YEAR}-01-01", "New Year's Day", "All offices"],
                [f"{YEAR}-02-17", "Lunar New Year (3 days)", "Ho Chi Minh City, Singapore"],
                [f"{YEAR}-04-03", "Good Friday", "Berlin"],
                [f"{YEAR}-04-30", "Reunification Day", "Ho Chi Minh City"],
                [f"{YEAR}-05-01", "Labour Day", "Ho Chi Minh City, Berlin, Singapore"],
                [f"{YEAR}-05-25", "Memorial Day", "New York"],
                [f"{YEAR}-07-03", "Independence Day (observed)", "New York"],
                [f"{YEAR}-08-10", "National Day (observed)", "Singapore"],
                [f"{YEAR}-09-02", "National Day", "Ho Chi Minh City"],
                [f"{YEAR}-10-03", "German Unity Day", "Berlin"],
                [f"{YEAR}-11-26", "Thanksgiving", "New York"],
                [f"{YEAR}-12-25", "Christmas Day", "All offices"],
                [f"{YEAR}-12-31", "Company Day", "All offices"],
            ],
        ),
        "Equipment budget": (
            ["Role", "Laptop", "Monitors", "Refresh cycle (years)"],
            [
                ["Software Engineer", "16-inch, 32 GB RAM", 2, 3],
                ["Product Designer", "16-inch, 32 GB RAM, colour-calibrated display", 2, 3],
                ["Product Manager", "14-inch, 16 GB RAM", 1, 4],
                ["Customer Support", "14-inch, 16 GB RAM", 1, 4],
                ["Sales", "14-inch, 16 GB RAM", 1, 4],
                ["Operations", "14-inch, 16 GB RAM", 1, 4],
            ],
        ),
    })


# ======================================================================
# 5. Git history (XLSX) + 6. Bug reports (DOCX)
# ======================================================================

def make_git_history():
    summary = daily_summary()
    contributors = defaultdict(list)
    for c in COMMITS:
        contributors[c["author"]].append(c)
    return write_xlsx(OUT / "hauworks-git-history.xlsx", {
        "Daily summary": (
            ["Date", "Day", "Commits", "People who committed", "Committers", "Issues"],
            [
                [r["day"].isoformat(), long_date(r["day"]), r["commits"], len(r["authors"]),
                 ", ".join(r["authors"]) or "nobody", ", ".join(r["issues"]) or "none"]
                for r in reversed(summary)
            ],
        ),
        "Weekly summary": (
            ["Week", "From", "To", "Commits", "People who committed", "Committers"],
            [
                [f"Week of {w[0]:%B} {w[0].day}, {w[0].year}", w[0].isoformat(), w[1].isoformat(),
                 len(w[2]), len({c["author"] for c in w[2]}),
                 ", ".join(sorted({c["author"] for c in w[2]})) or "nobody"]
                for w in weekly()
            ],
        ),
        "Commits": (
            ["Date", "Time", "Author", "Repository", "Commit", "Message", "Issue",
             "Files changed", "Lines added", "Lines deleted"],
            [
                [c["day"].isoformat(), c["time"], c["author"], c["repo"], c["hash"],
                 c["message"], c["issue"] or "-", c["files"], c["added"], c["deleted"]]
                for c in reversed(COMMITS)
            ],
        ),
        "Contributors": (
            ["Author", "Team", "Commits (last 28 days)", "First commit", "Last commit", "Repositories"],
            [
                [name, TEAM[name], len(cs), cs[0]["day"].isoformat(), cs[-1]["day"].isoformat(),
                 ", ".join(sorted({c["repo"] for c in cs}))]
                for name, cs in sorted(contributors.items(), key=lambda kv: -len(kv[1]))
            ],
        ),
        "Releases": (
            ["Version", "Date", "Repository", "Highlights"],
            [
                ["api v4.18.1", d(-1).isoformat(), "hauworks-api", "Hotfix for checkout timeouts PAY-502 (HW-231)"],
                ["api v4.18.0", d(-3).isoformat(), "hauworks-api", "Invoice currency fix (HW-240), new audit log filters"],
                ["mobile v2.9.4", d(-4).isoformat(), "hauworks-mobile", "Android 15 camera crash fix (HW-236)"],
                ["web v7.2.1", d(-5).isoformat(), "hauworks-web", "Daylight saving meeting time fix (HW-252)"],
                ["api v4.17.2", d(-8).isoformat(), "hauworks-api", "Password reset for plus-sign emails (HW-243)"],
                ["web v7.2.0", d(-12).isoformat(), "hauworks-web", "Dashboard pagination, first part of HW-241"],
            ],
        ),
    })


def make_bug_reports():
    document = new_docx(
        f"{COMPANY} Engineering Bug Reports",
        f"Issue tracker export, generated on {long_date(TODAY)}. Owner: Engineering.",
    )
    document.add_heading("Status overview", 1)
    add_table(document, ["Issue", "Title", "Severity", "Status", "Assignee"],
              [(b[0], b[1], b[4], b[5], b[8]) for b in BUGS])
    for (bug_id, title, code, repo, severity, status, reported, reporter, assignee,
         resolved, description, steps, cause, resolution) in BUGS:
        fix_commits = [c for c in COMMITS if c["issue"] == bug_id]
        document.add_heading(f"{bug_id}: {title}", 1)
        state = (
            f"resolved on {long_date(d(resolved))}" if resolved is not None and status == "Resolved"
            else f"closed as {status} on {long_date(d(resolved))}" if resolved is not None
            else f"{status.lower()}, not resolved yet"
        )
        # Mỗi dòng mở đầu bằng mã + tiêu đề bug: chunk nào bị cắt ra cũng còn biết nó nói về bug nào.
        tag = f"{bug_id} ({title})"
        lines = [
            f"{tag} status: {status}, {state}. Severity: {severity}. Repository: {repo}. "
            + (f"Error code: {code}." if code else "No error code."),
            f"{tag} was reported on {long_date(d(reported))} by {reporter} and is assigned to {assignee}.",
            f"{tag} description: {description}",
            f"{tag} steps to reproduce: {steps}",
            f"{tag} root cause: {cause}",
            f"{tag} resolution and next steps: {resolution}",
        ]
        if fix_commits:
            lines.append(f"{tag} related commits: " + "; ".join(
                f"{c['hash']} by {c['author']} on {c['day'].isoformat()} ({c['message']})" for c in fix_commits
            ) + ".")
        for line in lines:
            document.add_paragraph(line)

    document.add_heading("Weekly engineering reports", 1)
    for week in range(4):
        start = THIS_MONDAY - timedelta(days=7 * (week + 1))
        end = start + timedelta(days=6)
        cs = [c for c in COMMITS if start <= c["day"] <= end]
        people = sorted({c["author"] for c in cs})
        resolved = [b[0] for b in BUGS if b[9] is not None and start <= d(b[9]) <= end]
        opened = [b[0] for b in BUGS if start <= d(b[6]) <= end]
        document.add_heading(f"Week of {start:%B} {start.day} to {end:%B} {end.day}, {end.year}", 2)
        document.add_paragraph(
            f"From {start.isoformat()} to {end.isoformat()}: {len(cs)} commits by {len(people)} "
            f"people ({', '.join(people)}). Issues resolved: {', '.join(resolved) or 'none'}. "
            f"Issues opened: {', '.join(opened) or 'none'}."
        )
    path = OUT / "hauworks-bug-reports.docx"
    document.save(path)
    return path


# ======================================================================
# 7. Leave records (XLSX + biểu đồ tuần trước)
# ======================================================================

def make_leave_records():
    requests = []
    for i, (name, kind, start, end, status, approver, note) in enumerate(LEAVE_REQUESTS, start=1):
        requests.append([
            f"LR-{1000 + i}", name, TEAM[name], kind, start.isoformat(), end.isoformat(),
            len(working_days(start, end)), status, approver, note or "-",
        ])

    week_rows = []
    for day in LAST_WEEK:
        kinds = defaultdict(list)
        for name, kind, start, end, status, *_ in LEAVE_REQUESTS:
            if status == "Approved" and start <= day <= end:
                kinds[kind].append(name)
        who = [f"{n} ({k})" for k, names in kinds.items() for n in names]
        other = sum(len(v) for k, v in kinds.items() if k not in ("PTO", "Sick"))
        week_rows.append([
            day.isoformat(), long_date(day), len(who), len(kinds["PTO"]), len(kinds["Sick"]),
            other, ", ".join(who),
        ])
    total = sum(r[2] for r in week_rows)

    balances = []
    rng = random.Random(3)
    for name, team, _ in PEOPLE:
        used_pto = rng.randint(6, 15) + sum(
            len(working_days(s, e)) for n, k, s, e, st, *_ in LEAVE_REQUESTS
            if n == name and k == "PTO" and st == "Approved" and e < TODAY
        )
        used_pto = min(used_pto, 20)
        used_sick = rng.randint(0, 4) + sum(
            len(working_days(s, e)) for n, k, s, e, st, *_ in LEAVE_REQUESTS
            if n == name and k == "Sick" and e < TODAY
        )
        balances.append([name, team, 20, used_pto, 20 - used_pto, min(5, 20 - used_pto), used_sick, 10 - used_sick])

    def add_chart(wb):
        ws = wb["Last week"]
        chart = BarChart()
        chart.type = "col"
        chart.grouping = "stacked"
        chart.overlap = 100
        chart.title = f"People on leave, week of {LAST_WEEK[0]:%B} {LAST_WEEK[0].day}"
        chart.y_axis.title = "People"
        data = Reference(ws, min_col=4, max_col=6, min_row=1, max_row=6)
        cats = Reference(ws, min_col=2, min_row=2, max_row=6)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        chart.height, chart.width = 8, 16
        ws.add_chart(chart, "I2")
        ws.append([])
        ws.append([
            "Total", f"{LAST_WEEK[0].isoformat()} to {LAST_WEEK[4].isoformat()}", total,
            sum(r[3] for r in week_rows), sum(r[4] for r in week_rows), sum(r[5] for r in week_rows),
            f"{total} person-days of leave last week",
        ])

    return write_xlsx(OUT / "hauworks-leave-records.xlsx", {
        "Last week": (
            ["Date", "Day", "People on leave", "PTO", "Sick", "Other leave", "Who"],
            week_rows,
        ),
        "Leave requests": (
            ["Request", "Employee", "Team", "Type", "Start", "End", "Working days", "Status",
             "Approver", "Note"],
            requests,
        ),
        f"Balances {YEAR}": (
            ["Employee", "Team", "PTO entitlement", "PTO used", "PTO remaining",
             "Can carry over", "Sick days used", "Sick days remaining"],
            balances,
        ),
    }, extra=add_chart)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"Today = {TODAY.isoformat()}, yesterday = {YESTERDAY.isoformat()}, "
          f"last week = {LAST_WEEK[0].isoformat()}..{LAST_WEEK[4].isoformat()}")
    for make in (make_handbook, make_expense_policy, make_security_policy, make_travel,
                 make_git_history, make_bug_reports, make_leave_records):
        print(make())
