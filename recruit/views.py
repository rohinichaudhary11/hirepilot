import io
import json
from functools import wraps
from pathlib import Path

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Candidate, Document, Job, PendingAction, Stage
from .services import agent, cleaning, permissions, retrieval

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "sample_data" / "messy_candidates.csv"


# ---- helpers -----------------------------------------------------------------------

def writer_required(view):
    """Viewers are read-only. Enforced on the server, not just by hiding buttons."""
    @wraps(view)
    def inner(request, *a, **kw):
        if not permissions.can_write(request.user):
            return HttpResponseForbidden("Your role is read-only.")
        return view(request, *a, **kw)
    return inner


def manager_required(view):
    @wraps(view)
    def inner(request, *a, **kw):
        if not permissions.can_delete(request.user):
            return HttpResponseForbidden("Only a hiring manager can delete.")
        return view(request, *a, **kw)
    return inner


class JobForm(forms.ModelForm):
    class Meta:
        model = Job
        fields = ["title", "department", "location", "openings", "is_open", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}


class CandidateForm(forms.ModelForm):
    class Meta:
        model = Candidate
        fields = ["name", "email", "phone", "job", "stage", "location", "skills", "experience_years",
                  "notice_period_days", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


def _stage_error(user, candidate, stage):
    """Manual stage moves obey the same rules as the assistant's."""
    _, err = permissions.check_change(user, candidate, "stage", stage)
    return err


# ---- pipeline ----------------------------------------------------------------------

@login_required
def pipeline(request):
    job_id = request.GET.get("job")
    qs = Candidate.objects.select_related("job")
    if job_id:
        qs = qs.filter(job_id=job_id)
    items = list(qs)
    columns = [{"stage": s, "label": label, "items": [c for c in items if c.stage == s]} for s, label in Stage.choices]
    active = Candidate.objects.exclude(stage__in=[Stage.HIRED, Stage.REJECTED]).count()
    hired = Candidate.objects.filter(stage=Stage.HIRED).count()
    open_jobs = Job.objects.filter(is_open=True).count()
    joining_soon = Candidate.objects.filter(notice_period_days__lte=30).exclude(
        stage__in=[Stage.HIRED, Stage.REJECTED]
    ).count()
    return render(request, "recruit/pipeline.html", {
        "columns": columns, "jobs": Job.objects.all(), "job_id": job_id, "stages": Stage.choices,
        "active": active, "hired": hired, "open_jobs": open_jobs, "joining_soon": joining_soon,
        "recent_candidates": Candidate.objects.select_related("job")[:5],
    })


@login_required
@writer_required
@require_POST
def candidate_move(request, pk):
    c = get_object_or_404(Candidate, pk=pk)
    stage = request.POST.get("stage", "")
    err = _stage_error(request.user, c, stage)
    if err:
        messages.error(request, err)
    else:
        c.stage = stage
        c.save(update_fields=["stage", "updated_at"])
        messages.success(request, f"{c.name} moved to {c.get_stage_display()}.")
    nxt = request.POST.get("next", "")
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "pipeline")


# ---- jobs --------------------------------------------------------------------------

@login_required
def job_list(request):
    return render(request, "recruit/job_list.html", {"jobs": Job.objects.annotate(n=Count("candidates"))})


@login_required
@writer_required
def job_form(request, pk=None):
    job = get_object_or_404(Job, pk=pk) if pk else None
    form = JobForm(request.POST or None, instance=job)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Job saved.")
        return redirect("job_list")
    return render(request, "recruit/form.html", {"form": form, "title": "Edit job" if job else "New job", "back": "job_list"})


@login_required
@manager_required
@require_POST
def job_delete(request, pk):
    get_object_or_404(Job, pk=pk).delete()
    messages.success(request, "Job deleted (its candidates are kept, unassigned).")
    return redirect("job_list")


# ---- candidates --------------------------------------------------------------------

@login_required
def candidate_list(request):
    qs = Candidate.objects.select_related("job")
    q = request.GET.get("q", "").strip()
    stage = request.GET.get("stage", "")
    job = request.GET.get("job", "")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(skills__icontains=q) | Q(location__icontains=q))
    if stage in Stage.values:
        qs = qs.filter(stage=stage)
    if job.isdigit():
        qs = qs.filter(job_id=job)
    return render(request, "recruit/candidate_list.html", {
        "candidates": qs, "q": q, "stage": stage, "job": job, "stages": Stage.choices, "jobs": Job.objects.all(),
    })


@login_required
def candidate_detail(request, pk):
    c = get_object_or_404(Candidate.objects.select_related("job"), pk=pk)
    return render(request, "recruit/candidate_detail.html", {
        "c": c, "stages": Stage.choices, "history": c.proposals.exclude(status="pending")[:10],
    })


@login_required
@writer_required
def candidate_form(request, pk=None):
    c = get_object_or_404(Candidate, pk=pk) if pk else None
    form = CandidateForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        new_stage = form.cleaned_data["stage"]
        if c and new_stage != Candidate.objects.get(pk=c.pk).stage:
            err = _stage_error(request.user, Candidate.objects.get(pk=c.pk), new_stage)
            if err:
                form.add_error("stage", err)
        elif not c and new_stage in permissions.MANAGER_ONLY_STAGES and not permissions.can_delete(request.user):
            form.add_error("stage", "Only a hiring manager can create a candidate directly in this stage.")
        if not form.errors:
            saved = form.save()
            messages.success(request, "Candidate saved.")
            return redirect("candidate_detail", pk=saved.pk)
    return render(request, "recruit/form.html", {
        "form": form, "title": "Edit candidate" if c else "New candidate", "back": "candidate_list",
    })


@login_required
@manager_required
@require_POST
def candidate_delete(request, pk):
    get_object_or_404(Candidate, pk=pk).delete()
    messages.success(request, "Candidate deleted.")
    return redirect("candidate_list")


# ---- CSV import --------------------------------------------------------------------

@login_required
@writer_required
def import_csv(request):
    report = None
    if request.method == "POST" and request.FILES.get("file"):
        text = request.FILES["file"].read().decode("utf-8-sig", errors="replace")
        report = cleaning.clean_csv(text)
        request.session["import_rows"] = report["rows"]
    return render(request, "recruit/import.html", {"report": report})


@login_required
@writer_required
@require_POST
def import_commit(request):
    rows = request.session.pop("import_rows", [])
    n = cleaning.commit_rows(rows)
    messages.success(request, f"Imported {n} candidates.")
    return redirect("candidate_list")


@login_required
def sample_csv(request):
    if not SAMPLE_CSV.exists():
        raise Http404
    return FileResponse(open(SAMPLE_CSV, "rb"), as_attachment=True, filename="messy_candidates.csv", content_type="text/csv")


# ---- documents ---------------------------------------------------------------------

def extract_text(upload):
    data = upload.read()
    if upload.name.lower().endswith(".pdf"):
        from pypdf import PdfReader
        return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    return data.decode("utf-8-sig", errors="replace")


@login_required
def document_list(request):
    return render(request, "recruit/document_list.html", {"docs": Document.objects.annotate(n=Count("chunks"))})


@login_required
def document_detail(request, pk):
    doc = get_object_or_404(Document, pk=pk)
    return render(request, "recruit/document_detail.html", {"doc": doc, "chunks": doc.chunks.all()})


@login_required
@writer_required
@require_POST
def document_upload(request):
    f = request.FILES.get("file")
    if not f or not f.name.lower().endswith((".txt", ".md", ".pdf")):
        messages.error(request, "Please upload a .txt, .md or .pdf file.")
        return redirect("document_list")
    try:
        text = extract_text(f).strip()
    except Exception:
        text = ""
    if not text:
        messages.error(request, "Couldn't read any text from that file (scanned PDFs aren't supported).")
        return redirect("document_list")
    title = request.POST.get("title") or Path(f.name).stem.replace("_", " ").title()
    doc = Document.objects.create(title=title, filename=f.name, content=text)
    retrieval.index_document(doc)
    messages.success(request, f"Uploaded '{doc.title}' and indexed it for the assistant.")
    return redirect("document_list")


@login_required
@manager_required
@require_POST
def document_delete(request, pk):
    get_object_or_404(Document, pk=pk).delete()
    messages.success(request, "Document deleted.")
    return redirect("document_list")


# ---- AI assistant API --------------------------------------------------------------

@login_required
@require_POST
def api_chat(request):
    try:
        body = json.loads(request.body)
        question = str(body.get("message", "")).strip()
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Bad request"}, status=400)
    if not question:
        return JsonResponse({"error": "Empty message"}, status=400)
    return JsonResponse(agent.chat(request.user, question, body.get("history")))


@login_required
@require_POST
def api_action_confirm(request, pk):
    """The ONLY place an agent proposal becomes a real change. The server re-validates everything."""
    with transaction.atomic():
        action = get_object_or_404(
            PendingAction.objects.select_for_update().select_related("candidate"), pk=pk, user=request.user)
        if action.status != PendingAction.PENDING:
            return JsonResponse({"error": f"Already {action.status}."}, status=409)
        cand = action.candidate
        if permissions.current_value(cand, action.field) != action.old_value:
            action.status, action.result = PendingAction.FAILED, "Candidate changed since this was proposed; please ask again."
        else:
            value, err = permissions.check_change(request.user, cand, action.field, action.new_value)
            if err:
                action.status, action.result = PendingAction.FAILED, err
            else:
                setattr(cand, action.field, value)
                cand.save()
                action.status, action.result = PendingAction.CONFIRMED, "Applied."
        action.resolved_at = timezone.now()
        action.save()
    code = 200 if action.status == PendingAction.CONFIRMED else 403
    return JsonResponse(agent.serialize_action(action), status=code)


@login_required
@require_POST
def api_action_reject(request, pk):
    action = get_object_or_404(PendingAction, pk=pk, user=request.user)
    if action.status != PendingAction.PENDING:
        return JsonResponse({"error": f"Already {action.status}."}, status=409)
    action.status, action.result, action.resolved_at = PendingAction.REJECTED, "Dismissed by user.", timezone.now()
    action.save()
    return JsonResponse(agent.serialize_action(action))
