from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="recruit/login.html", redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", views.pipeline, name="pipeline"),
    path("jobs/", views.job_list, name="job_list"),
    path("jobs/new/", views.job_form, name="job_new"),
    path("jobs/<int:pk>/edit/", views.job_form, name="job_edit"),
    path("jobs/<int:pk>/delete/", views.job_delete, name="job_delete"),
    path("candidates/", views.candidate_list, name="candidate_list"),
    path("candidates/new/", views.candidate_form, name="candidate_new"),
    path("candidates/<int:pk>/", views.candidate_detail, name="candidate_detail"),
    path("candidates/<int:pk>/edit/", views.candidate_form, name="candidate_edit"),
    path("candidates/<int:pk>/delete/", views.candidate_delete, name="candidate_delete"),
    path("candidates/<int:pk>/move/", views.candidate_move, name="candidate_move"),
    path("import/", views.import_csv, name="import_csv"),
    path("import/commit/", views.import_commit, name="import_commit"),
    path("import/sample.csv", views.sample_csv, name="sample_csv"),
    path("documents/", views.document_list, name="document_list"),
    path("documents/upload/", views.document_upload, name="document_upload"),
    path("documents/<int:pk>/", views.document_detail, name="document_detail"),
    path("documents/<int:pk>/delete/", views.document_delete, name="document_delete"),
    path("api/chat/", views.api_chat, name="api_chat"),
    path("api/actions/<int:pk>/confirm/", views.api_action_confirm, name="api_action_confirm"),
    path("api/actions/<int:pk>/reject/", views.api_action_reject, name="api_action_reject"),
]
