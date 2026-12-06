"""Clean a deliberately messy recruiter spreadsheet export.

Pure functions plus one orchestrator (`clean_csv`) that returns cleaned rows and a
human-readable report of every fix, so nothing is changed silently.
"""
import csv
import difflib
import io
import re

from ..models import Candidate, Job, Stage

HEADER_ALIASES = {
    "name": {"name", "full name", "candidate", "candidate name", "fullname"},
    "email": {"email", "e-mail", "email id", "mail", "email address"},
    "phone": {"phone", "phone no", "phone no.", "mobile", "contact", "phone number", "ph"},
    "job": {"job", "role", "applied for", "position", "applied role", "job title"},
    "stage": {"stage", "status", "hiring stage", "round", "pipeline stage"},
    "experience": {"experience", "exp", "yrs exp", "years of experience", "experience (yrs)", "exp (yrs)"},
    "notice": {"notice", "notice period", "np", "joining time", "availability", "notice (days)"},
    "location": {"location", "city", "current location", "loc"},
    "skills": {"skills", "skill set", "key skills", "tech", "tech stack"},
    "notes": {"notes", "comments", "remarks"},
}

STAGE_ALIASES = {
    "applied": Stage.APPLIED, "new": Stage.APPLIED, "application received": Stage.APPLIED, "applicant": Stage.APPLIED,
    "screen": Stage.SCREENING, "screening": Stage.SCREENING, "phone screen": Stage.SCREENING, "hr round": Stage.SCREENING,
    "interview": Stage.INTERVIEW, "interviewing": Stage.INTERVIEW, "tech round": Stage.INTERVIEW,
    "technical": Stage.INTERVIEW, "interview scheduled": Stage.INTERVIEW, "in interview": Stage.INTERVIEW,
    "offer": Stage.OFFER, "offered": Stage.OFFER, "offer sent": Stage.OFFER, "offer extended": Stage.OFFER,
    "hired": Stage.HIRED, "joined": Stage.HIRED, "selected": Stage.HIRED, "accepted": Stage.HIRED,
    "rejected": Stage.REJECTED, "reject": Stage.REJECTED, "declined": Stage.REJECTED, "no": Stage.REJECTED,
    "not selected": Stage.REJECTED, "dropped": Stage.REJECTED,
}

SKILL_CASE = {
    "js": "JavaScript", "javascript": "JavaScript", "ts": "TypeScript", "typescript": "TypeScript",
    "py": "Python", "python": "Python", "reactjs": "React", "react.js": "React", "react": "React",
    "node": "Node.js", "nodejs": "Node.js", "node.js": "Node.js", "sql": "SQL", "aws": "AWS",
    "django": "Django", "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "mongo": "MongoDB",
    "mongodb": "MongoDB", "html": "HTML", "css": "CSS", "java": "Java", "docker": "Docker",
    "figma": "Figma", "excel": "Excel", "seo": "SEO", "ml": "Machine Learning",
}

EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}$")


def _norm_header(h):
    return re.sub(r"\s+", " ", (h or "").strip().lower())


def map_headers(headers):
    mapping = {}
    for h in headers:
        for canon, aliases in HEADER_ALIASES.items():
            if _norm_header(h) in aliases and canon not in mapping.values():
                mapping[h] = canon
                break
    return mapping


def clean_name(raw):
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if "," in s:  # "SHARMA, priya" -> "priya SHARMA"
        last, _, first = s.partition(",")
        s = f"{first.strip()} {last.strip()}"
    return " ".join(w.capitalize() if (w.isupper() or w.islower()) else w for w in s.split(" ")).strip()


def clean_email(raw):
    s = (raw or "").strip().lower().strip("<>;,. ")
    return s if EMAIL_RE.match(s) else None


def clean_phone(raw):
    """Returns '' for blank, None for unreadable, else a normalised number."""
    s = (raw or "").strip()
    if not s:
        return ""
    plus = s.startswith("+")
    digits = re.sub(r"\D", "", s)
    if len(digits) == 10 and not plus:
        return f"+91 {digits[:5]} {digits[5:]}"  # bare 10-digit numbers assumed Indian
    if len(digits) == 12 and digits.startswith("91"):
        return f"+91 {digits[2:7]} {digits[7:]}"
    if 7 <= len(digits) <= 15:
        return ("+" if plus else "") + digits
    return None


def clean_experience(raw):
    s = (raw or "").strip().lower()
    if not s:
        return None
    if s in {"fresher", "fresh", "none", "nil", "na", "n/a"}:
        return 0.0
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    val = float(m.group(1))
    if "month" in s or re.search(r"\bmos?\b", s):
        val = round(val / 12, 1)
    return round(min(val, 60), 1)


def clean_notice(raw):
    """Days, or None if unknown. 'immediate' -> 0, '2 weeks' -> 14, '1 month' -> 30, '45' -> 45."""
    s = (raw or "").strip().lower()
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return 0 if re.search(r"immediate|asap|available now|no notice|serving", s) else None
    n = float(m.group(1))
    if "week" in s or re.search(r"\bwks?\b", s):
        n *= 7
    elif "month" in s or re.search(r"\bmos?\b", s):
        n *= 30
    return int(round(n))


def clean_skills(raw):
    seen, out = set(), []
    for part in re.split(r"[;,|/\n]+", raw or ""):
        p = part.strip()
        if not p:
            continue
        label = SKILL_CASE.get(p.lower())
        if label is None:
            mixed = p != p.lower() and p != p.upper()
            label = p if (mixed or len(p) <= 3) else p.title()
        if label.lower() not in seen:
            seen.add(label.lower())
            out.append(label)
    return ", ".join(out)


def clean_stage(raw):
    """Returns (Stage, defaulted?)."""
    s = re.sub(r"\s+", " ", (raw or "").strip().lower())
    if not s:
        return Stage.APPLIED, True
    if s in STAGE_ALIASES:
        return STAGE_ALIASES[s], False
    close = difflib.get_close_matches(s, STAGE_ALIASES.keys(), n=1, cutoff=0.75)
    if close:
        return STAGE_ALIASES[close[0]], False
    return Stage.APPLIED, True


def match_job(raw, known_titles):
    """Fuzzy-match free-text role to an existing job title. Returns (title, matched_existing)."""
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return "", False
    lowered = {t.lower(): t for t in known_titles}
    if s.lower() in lowered:
        return lowered[s.lower()], True
    close = difflib.get_close_matches(s.lower(), lowered.keys(), n=1, cutoff=0.72)
    if close:
        return lowered[close[0]], True
    return (s.title() if (s.islower() or s.isupper()) else s), False


def clean_csv(text):
    """Returns {rows, skipped, summary}. Each row carries `changes` describing every fix applied."""
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    mapping = map_headers(reader.fieldnames or [])
    if "email" not in mapping.values() or "name" not in mapping.values():
        return {"rows": [], "skipped": [], "summary": {"error": "CSV needs at least a name column and an email column."}}

    known_titles = list(Job.objects.values_list("title", flat=True))
    existing_emails = set(Candidate.objects.values_list("email", flat=True))
    seen_emails, rows, skipped, new_jobs = set(), [], [], []

    for lineno, raw in enumerate(reader, start=2):
        rec = {mapping[h]: (v or "") for h, v in raw.items() if h in mapping and isinstance(v, str)}
        if not any(v.strip() for v in rec.values()):
            continue  # blank line
        g = lambda k: rec.get(k, "").strip()  # noqa: E731
        changes = []

        email = clean_email(rec.get("email"))
        if not email:
            skipped.append({"line": lineno, "name": g("name"), "reason": f"invalid or missing email ({g('email') or 'blank'})"})
            continue
        if email != g("email"):
            changes.append("email tidied")
        if email in seen_emails:
            skipped.append({"line": lineno, "name": g("name"), "reason": f"duplicate of an earlier row ({email})"})
            continue
        if email in existing_emails:
            skipped.append({"line": lineno, "name": g("name"), "reason": f"already in the database ({email})"})
            continue
        seen_emails.add(email)

        name = clean_name(rec.get("name"))
        if not name:
            skipped.append({"line": lineno, "name": "", "reason": "missing name"})
            continue
        if name != g("name"):
            changes.append(f"name '{g('name')}' -> '{name}'")

        phone = clean_phone(rec.get("phone"))
        if phone is None:
            changes.append(f"phone '{g('phone')}' unreadable, dropped")
            phone = ""
        elif phone != g("phone"):
            changes.append("phone normalised")

        stage, defaulted = clean_stage(rec.get("stage"))
        if defaulted:
            changes.append(f"stage '{g('stage')}' unknown/blank -> Applied")
        elif str(stage) != g("stage").lower():
            changes.append(f"stage '{g('stage')}' -> {stage.label}")

        job_title, matched = match_job(rec.get("job"), known_titles)
        if job_title and not matched:
            if job_title not in new_jobs:
                new_jobs.append(job_title)
                known_titles.append(job_title)
            changes.append(f"new job '{job_title}' will be created")
        elif job_title and job_title != g("job"):
            changes.append(f"role '{g('job')}' -> '{job_title}'")

        exp = clean_experience(rec.get("experience"))
        if g("experience") and exp is None:
            changes.append(f"experience '{g('experience')}' unreadable, left blank")
        elif exp is not None and g("experience") != str(exp):
            changes.append(f"experience '{g('experience')}' -> {exp} yrs")

        notice = clean_notice(rec.get("notice"))
        if g("notice") and notice is None:
            changes.append(f"notice '{g('notice')}' unreadable, left blank")
        elif notice is not None and g("notice") != str(notice):
            changes.append(f"notice '{g('notice')}' -> {notice} days")

        skills = clean_skills(rec.get("skills"))
        if skills != g("skills"):
            changes.append("skills normalised")

        rows.append({
            "line": lineno, "name": name, "email": email, "phone": phone, "job": job_title,
            "stage": str(stage), "location": re.sub(r"\s+", " ", g("location")).title(),
            "skills": skills, "experience_years": exp, "notice_period_days": notice,
            "notes": g("notes"), "changes": changes,
        })

    return {
        "rows": rows,
        "skipped": skipped,
        "summary": {
            "total": len(rows) + len(skipped),
            "importable": len(rows),
            "skipped": len(skipped),
            "fixed": sum(1 for r in rows if r["changes"]),
            "new_jobs": new_jobs,
        },
    }


def commit_rows(rows):
    """Create jobs/candidates from cleaned rows. Returns the number of candidates created."""
    created = 0
    for r in rows:
        job = None
        if r["job"]:
            job = Job.objects.filter(title__iexact=r["job"]).first() or Job.objects.create(title=r["job"])
        _, was_created = Candidate.objects.get_or_create(
            email=r["email"],
            defaults=dict(
                name=r["name"], phone=r["phone"], job=job, stage=r["stage"], location=r["location"],
                skills=r["skills"], experience_years=r["experience_years"],
                notice_period_days=r["notice_period_days"], notes=r["notes"],
            ),
        )
        created += was_created
    return created
