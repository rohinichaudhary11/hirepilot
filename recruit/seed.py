"""Demo data: three users (one per role), jobs, policy documents and a few clean candidates."""
from django.contrib.auth.models import User

from .models import Candidate, Document, Job, Profile, Role
from .services import retrieval

DEMO_PASSWORD = "demo1234"

POLICIES = {
    "Notice Period & Joining Policy": """# Notice Period & Joining Policy

## Who counts as "joining soon"
A candidate is considered **available to join soon** when their notice period is 30 days or less.
Candidates with an immediate notice period (0 days) are treated as **immediate joiners** and get priority for urgent roles.

## Notice periods above 30 days
Candidates with a notice period of 31 to 60 days are "standard availability". Candidates above 60 days need written approval from the hiring manager before an offer is made, because the role may go unfilled for too long.

## Buy-outs
The company may buy out up to 30 days of a candidate's notice period for senior roles only. Buy-outs must be approved by the hiring manager.
""",
    "Hiring Process & Offer Approval": """# Hiring Process & Offer Approval

## Stages
Every candidate moves through: Applied, Screening, Interview, Offer, Hired. A candidate can be Rejected at any stage.

## Screening
Recruiters run a 20 minute phone screen covering motivation, salary expectations and notice period.

## Interviews
Each candidate has two interviews: a technical round and a culture round. A candidate needs a positive recommendation from both to reach Offer.

## Offers
Only a hiring manager may move a candidate to the Offer or Hired stage. Recruiters may move candidates up to the Interview stage and may add notes.
Offers are valid for 7 days.

## Rejections
Always record a short reason in the candidate's notes when rejecting.
""",
    "Referral Bonus Policy": """# Referral Bonus Policy

Employees who refer a successful hire receive a bonus of 1,000 after the new hire completes 90 days.
Referrals for engineering roles receive a bonus of 1,500.
Hiring managers and recruiters are not eligible for referral bonuses on roles they are hiring for.
""",
}

JOBS = [
    ("Backend Engineer", "Engineering", "Remote", 2, "Build and maintain Django/Python APIs and data pipelines."),
    ("Frontend Engineer", "Engineering", "Bengaluru", 1, "React interfaces for our customer dashboard."),
    ("Product Designer", "Design", "Mumbai", 1, "Own the design system and user research."),
    ("Data Analyst", "Analytics", "Remote", 1, "Dashboards, SQL, and hiring-funnel analytics."),
]

# name, email, phone, job, stage, location, skills, exp, notice, notes
CANDIDATES = [
    ("Aarav Mehta", "aarav.mehta@example.com", "+91 98765 43210", "Backend Engineer", "interview", "Pune", "Python, Django, PostgreSQL", 4.0, 15, "Strong system design."),
    ("Priya Nair", "priya.nair@example.com", "+91 91234 56780", "Backend Engineer", "screening", "Kochi", "Python, Flask, AWS", 3.0, 0, "Immediate joiner."),
    ("Rohan Gupta", "rohan.gupta@example.com", "+91 99887 76655", "Backend Engineer", "applied", "Delhi", "Java, Spring, SQL", 6.5, 60, ""),
    ("Sneha Iyer", "sneha.iyer@example.com", "+91 90000 11122", "Frontend Engineer", "interview", "Bengaluru", "React, TypeScript, CSS", 5.0, 30, "Great portfolio."),
    ("Karan Singh", "karan.singh@example.com", "+91 98111 22233", "Frontend Engineer", "offer", "Gurugram", "React, JavaScript, Node.js", 7.0, 45, "Offer pending approval."),
    ("Meera Joshi", "meera.joshi@example.com", "+91 97000 33344", "Product Designer", "screening", "Mumbai", "Figma, Research, Prototyping", 4.5, 20, ""),
    ("Vikram Rao", "vikram.rao@example.com", "+91 96000 44455", "Data Analyst", "applied", "Hyderabad", "SQL, Excel, Python", 2.0, 7, "Available next week."),
    ("Ananya Das", "ananya.das@example.com", "+91 95000 55566", "Data Analyst", "interview", "Kolkata", "SQL, Tableau, Statistics", 3.5, 90, "Serving long notice."),
    ("Dev Malhotra", "dev.malhotra@example.com", "+91 94000 66677", "Backend Engineer", "hired", "Noida", "Python, Django, Docker", 5.0, 0, "Joined last month."),
    ("Isha Kapoor", "isha.kapoor@example.com", "+91 93000 77788", "Product Designer", "rejected", "Jaipur", "Figma, Illustration", 1.0, 30, "Not enough experience for senior role."),
    ("Nikhil Bose", "nikhil.bose@example.com", "+91 92000 88899", "Frontend Engineer", "applied", "Chennai", "Vue, JavaScript, HTML", 3.0, 25, ""),
    ("Tara Menon", "tara.menon@example.com", "+91 91000 99900", "Backend Engineer", "interview", "Remote", "Go, Python, Kubernetes", 8.0, 30, "Staff-level."),
]


def seed():
    """Idempotent. Returns True if it created data."""
    if Job.objects.exists() or Candidate.objects.exists():
        return False
    for username, role in (("manager", Role.MANAGER), ("recruiter", Role.RECRUITER), ("viewer", Role.VIEWER)):
        user, _ = User.objects.get_or_create(username=username)
        user.set_password(DEMO_PASSWORD)
        user.save()
        Profile.objects.update_or_create(user=user, defaults={"role": role})
    jobs = {}
    for title, dept, loc, openings, desc in JOBS:
        jobs[title] = Job.objects.create(title=title, department=dept, location=loc, openings=openings, description=desc)
    for name, email, phone, job, stage, loc, skills, exp, notice, notes in CANDIDATES:
        Candidate.objects.create(name=name, email=email, phone=phone, job=jobs[job], stage=stage, location=loc,
                                 skills=skills, experience_years=exp, notice_period_days=notice, notes=notes)
    for title, text in POLICIES.items():
        doc = Document.objects.create(title=title, filename=title.lower().replace(" ", "_").replace("&", "and") + ".md", content=text)
        retrieval.index_document(doc)
    return True
