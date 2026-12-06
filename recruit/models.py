from django.conf import settings
from django.db import models


class Role(models.TextChoices):
    MANAGER = "manager", "Hiring manager"
    RECRUITER = "recruiter", "Recruiter"
    VIEWER = "viewer", "Viewer (read-only)"


class Stage(models.TextChoices):
    APPLIED = "applied", "Applied"
    SCREENING = "screening", "Screening"
    INTERVIEW = "interview", "Interview"
    OFFER = "offer", "Offer"
    HIRED = "hired", "Hired"
    REJECTED = "rejected", "Rejected"


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.VIEWER)

    def __str__(self):
        return f"{self.user.username} ({self.role})"


class Job(models.Model):
    title = models.CharField(max_length=200)
    department = models.CharField(max_length=100, blank=True)
    location = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    openings = models.PositiveIntegerField(default=1)
    is_open = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_open", "title"]

    def __str__(self):
        return self.title


class Candidate(models.Model):
    name = models.CharField(max_length=200)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=40, blank=True)
    job = models.ForeignKey(Job, null=True, blank=True, on_delete=models.SET_NULL, related_name="candidates")
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.APPLIED)
    location = models.CharField(max_length=100, blank=True)
    skills = models.CharField(max_length=300, blank=True, help_text="Comma separated")
    experience_years = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    notice_period_days = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.name

    @property
    def skill_list(self):
        return [s.strip() for s in self.skills.split(",") if s.strip()]


class Document(models.Model):
    title = models.CharField(max_length=200)
    filename = models.CharField(max_length=200, blank=True)
    content = models.TextField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return self.title


class DocChunk(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    index = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        ordering = ["document_id", "index"]


class PendingAction(models.Model):
    """A change proposed by the AI agent. Nothing is applied until a user confirms it."""

    PENDING, CONFIRMED, REJECTED, FAILED = "pending", "confirmed", "rejected", "failed"
    STATUS = [(PENDING, "Pending"), (CONFIRMED, "Confirmed"), (REJECTED, "Rejected"), (FAILED, "Failed")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name="proposals")
    field = models.CharField(max_length=40)
    old_value = models.CharField(max_length=500, blank=True)
    new_value = models.CharField(max_length=500, blank=True)
    reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default=PENDING)
    result = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
