import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Candidate, Job, PendingAction, Profile, Role
from .seed import DEMO_PASSWORD, seed
from .services import agent, cleaning, permissions, retrieval


def make_user(name, role):
    u = User.objects.create_user(name, password=DEMO_PASSWORD)
    Profile.objects.create(user=u, role=role)
    return u


class CleaningTests(TestCase):
    def test_notice_parsing(self):
        c = cleaning
        self.assertEqual(c.clean_notice("Immediate"), 0)
        self.assertEqual(c.clean_notice("2 weeks"), 14)
        self.assertEqual(c.clean_notice("1 month"), 30)
        self.assertEqual(c.clean_notice("serving 45 days"), 45)
        self.assertEqual(c.clean_notice("3 months"), 90)
        self.assertIsNone(c.clean_notice("NA"))

    def test_other_fields(self):
        self.assertEqual(cleaning.clean_name("PATEL, amit"), "Amit Patel")
        self.assertEqual(cleaning.clean_name("  riya   SHARMA "), "Riya Sharma")
        self.assertIsNone(cleaning.clean_email("broken@example"))
        self.assertEqual(cleaning.clean_phone("98765-12345"), "+91 98765 12345")
        self.assertEqual(cleaning.clean_experience("8 months"), 0.7)
        self.assertEqual(cleaning.clean_skills("js, reactjs, JS ,python"), "JavaScript, React, Python")

    def test_sample_csv_report(self):
        seed()
        text = open(cleaning.__file__.replace("recruit/services/cleaning.py", "").replace("recruit\\services\\cleaning.py", "") + "sample_data/messy_candidates.csv", encoding="utf-8").read()
        rep = cleaning.clean_csv(text)
        reasons = " | ".join(s["reason"] for s in rep["skipped"])
        self.assertIn("invalid or missing email", reasons)
        self.assertIn("duplicate of an earlier row", reasons)
        self.assertIn("already in the database", reasons)
        self.assertIn("missing", reasons)
        self.assertIn("Devops Engineer", rep["summary"]["new_jobs"])
        emails = [r["email"] for r in rep["rows"]]
        self.assertEqual(len(emails), len(set(emails)))
        before = Candidate.objects.count()
        n = cleaning.commit_rows(rep["rows"])
        self.assertEqual(Candidate.objects.count(), before + n)
        self.assertEqual(cleaning.commit_rows(rep["rows"]), 0)  # idempotent


class RetrievalTests(TestCase):
    def setUp(self):
        seed()

    def test_finds_policy_and_cites_section(self):
        hits = retrieval.search("who counts as joining soon notice period")
        self.assertTrue(hits)
        self.assertIn("30 days", hits[0]["chunk"].text)

    def test_unrelated_returns_nothing(self):
        self.assertEqual(retrieval.search("relocation allowance for moving abroad"), [])


class PermissionTests(TestCase):
    def setUp(self):
        seed()
        self.c = Candidate.objects.get(email="priya.nair@example.com")  # screening

    def test_viewer_cannot(self):
        _, err = permissions.check_change(User.objects.get(username="viewer"), self.c, "stage", "interview")
        self.assertIn("not allowed", err)

    def test_recruiter_limits(self):
        r = User.objects.get(username="recruiter")
        self.assertIsNone(permissions.check_change(r, self.c, "stage", "interview")[1])
        self.assertIn("manager", permissions.check_change(r, self.c, "stage", "hired")[1])
        self.assertIn("not allowed", permissions.check_change(r, self.c, "notice_period_days", "10")[1])

    def test_non_whitelisted_field(self):
        m = User.objects.get(username="manager")
        self.assertIn("not a field", permissions.check_change(m, self.c, "email", "x@y.com")[1])

    def test_manager_ok(self):
        m = User.objects.get(username="manager")
        self.assertEqual(permissions.check_change(m, self.c, "stage", "offer")[0], "offer")


def fake_llm(script):
    """Build an llm(messages) stub from a list of assistant messages."""
    it = iter(script)
    return lambda messages: next(it)


def call(name, args, cid="1"):
    return {"content": "", "tool_calls": [{"id": cid, "function": {"name": name, "arguments": json.dumps(args)}}]}


class AgentTests(TestCase):
    def setUp(self):
        seed()
        self.rec = User.objects.get(username="recruiter")

    def test_joining_soon_uses_both_sources_and_cites(self):
        llm = fake_llm([
            call("search_documents", {"query": "joining soon notice period"}, "a"),
            call("search_candidates", {"max_notice_days": 30}, "b"),
            {"content": "Joining soon means <=30 days [D1#1]. Priya Nair [C%d] is immediate." % Candidate.objects.get(email="priya.nair@example.com").id},
        ])
        out = agent.chat(self.rec, "who can join soon?", llm=llm)
        ids = [s["id"] for s in out["sources"]]
        self.assertIn("D1#1", ids)
        self.assertTrue(any(i.startswith("C") for i in ids))

    def test_fabricated_citation_is_stripped(self):
        llm = fake_llm([{"content": "Made up claim [C9999] [D77#3]."}])
        out = agent.chat(self.rec, "anything", llm=llm)
        self.assertNotIn("C9999", out["answer"])
        self.assertEqual(out["sources"], [])

    def test_no_answer_says_dont_know(self):
        llm = fake_llm([call("search_documents", {"query": "relocation allowance"}), {"content": ""}])
        out = agent.chat(self.rec, "what is the relocation allowance?", llm=llm)
        self.assertIn("I don't know", out["answer"])

    def test_proposal_does_not_change_anything(self):
        c = Candidate.objects.get(email="priya.nair@example.com")
        llm = fake_llm([
            call("propose_change", {"candidate_id": c.id, "field": "stage", "new_value": "interview", "reason": "passed screen"}),
            {"content": "I've proposed moving Priya to Interview. Please confirm."},
        ])
        out = agent.chat(self.rec, "move priya to interview", llm=llm)
        c.refresh_from_db()
        self.assertEqual(c.stage, "screening")  # untouched
        self.assertEqual(len(out["proposals"]), 1)
        self.assertEqual(PendingAction.objects.get().status, "pending")

    def test_forbidden_proposal_is_refused_not_created(self):
        c = Candidate.objects.get(email="priya.nair@example.com")
        llm = fake_llm([
            call("propose_change", {"candidate_id": c.id, "field": "stage", "new_value": "hired"}),
            {"content": "Only a manager can do that."},
        ])
        out = agent.chat(self.rec, "hire priya", llm=llm)
        self.assertEqual(out["proposals"], [])
        self.assertEqual(PendingAction.objects.count(), 0)

    def test_offline_without_key_is_honest(self):
        with self.settings(LLM_API_KEY=""):
            out = agent.chat(self.rec, "what is the relocation allowance?")
        self.assertIn("I don't know", out["answer"])


class ConfirmFlowTests(TestCase):
    def setUp(self):
        seed()
        self.c = Candidate.objects.get(email="priya.nair@example.com")

    def _propose(self, username, field="stage", value="interview"):
        user = User.objects.get(username=username)
        return PendingAction.objects.create(user=user, candidate=self.c, field=field,
                                            old_value=permissions.current_value(self.c, field), new_value=value)

    def _post(self, username, action, verb="confirm"):
        self.client.login(username=username, password=DEMO_PASSWORD)
        return self.client.post(reverse(f"api_action_{verb}", args=[action.id]))

    def test_confirm_applies(self):
        a = self._propose("recruiter")
        r = self._post("recruiter", a)
        self.assertEqual(r.status_code, 200)
        self.c.refresh_from_db()
        self.assertEqual(self.c.stage, "interview")

    def test_server_blocks_when_permission_missing_at_confirm(self):
        a = self._propose("recruiter", value="hired")  # forged / stale proposal
        r = self._post("recruiter", a)
        self.assertEqual(r.status_code, 403)
        self.c.refresh_from_db()
        self.assertEqual(self.c.stage, "screening")
        a.refresh_from_db()
        self.assertEqual(a.status, "failed")

    def test_viewer_cannot_confirm(self):
        a = self._propose("viewer")
        self.assertEqual(self._post("viewer", a).status_code, 403)
        self.c.refresh_from_db()
        self.assertEqual(self.c.stage, "screening")

    def test_cannot_confirm_someone_elses_action(self):
        a = self._propose("recruiter")
        self.assertEqual(self._post("manager", a).status_code, 404)

    def test_cannot_confirm_twice(self):
        a = self._propose("recruiter")
        self._post("recruiter", a)
        self.assertEqual(self._post("recruiter", a).status_code, 409)

    def test_stale_proposal_rejected(self):
        a = self._propose("recruiter")
        self.c.stage = "interview"
        self.c.save()
        self.c.refresh_from_db()
        a.old_value = "screening"
        a.save()
        self.assertEqual(self._post("recruiter", a).status_code, 403)

    def test_dismiss(self):
        a = self._propose("recruiter")
        self._post("recruiter", a, "reject")
        self.c.refresh_from_db()
        self.assertEqual(self.c.stage, "screening")


class CrudViewTests(TestCase):
    def setUp(self):
        seed()

    def login(self, name):
        self.client.login(username=name, password=DEMO_PASSWORD)

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("pipeline")).status_code, 302)

    def test_pages_render(self):
        self.login("manager")
        for name in ("pipeline", "candidate_list", "job_list", "document_list", "import_csv", "candidate_new", "job_new"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_viewer_is_read_only(self):
        self.login("viewer")
        c = Candidate.objects.first()
        self.assertEqual(self.client.get(reverse("candidate_new")).status_code, 403)
        self.assertEqual(self.client.post(reverse("candidate_move", args=[c.id]), {"stage": "interview"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("candidate_delete", args=[c.id])).status_code, 403)

    def test_recruiter_cannot_delete_or_offer(self):
        self.login("recruiter")
        c = Candidate.objects.get(email="priya.nair@example.com")
        self.assertEqual(self.client.post(reverse("candidate_delete", args=[c.id])).status_code, 403)
        self.client.post(reverse("candidate_move", args=[c.id]), {"stage": "offer"})
        c.refresh_from_db()
        self.assertEqual(c.stage, "screening")

    def test_create_and_update_candidate(self):
        self.login("recruiter")
        job = Job.objects.first()
        r = self.client.post(reverse("candidate_new"), {"name": "Test Person", "email": "t@example.com", "job": job.id,
                                                          "stage": "applied", "notice_period_days": 10})
        self.assertEqual(r.status_code, 302)
        c = Candidate.objects.get(email="t@example.com")
        self.client.post(reverse("candidate_edit", args=[c.id]), {"name": "Test P", "email": "t@example.com", "stage": "screening"})
        c.refresh_from_db()
        self.assertEqual((c.name, c.stage), ("Test P", "screening"))

    def test_chat_endpoint(self):
        self.login("manager")
        with mock.patch("recruit.services.agent.llm_chat", side_effect=lambda m: {"content": "Hi"}), self.settings(LLM_API_KEY="x"):
            r = self.client.post(reverse("api_chat"), data=json.dumps({"message": "hello"}), content_type="application/json")
        self.assertEqual(r.json()["answer"], "Hi")

    def test_upload_document(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.login("manager")
        f = SimpleUploadedFile("relocation.txt", b"Relocation allowance is 5000 for engineers who move cities.")
        self.client.post(reverse("document_upload"), {"file": f})
        self.assertTrue(retrieval.search("relocation allowance"))


class SearchToolTests(TestCase):
    def setUp(self):
        seed()
        self.ctx = agent.ToolContext(User.objects.get(username="recruiter"))

    def test_sentence_style_name_query_still_finds_person(self):
        res = agent.tool_search_candidates(self.ctx, text="Mark Priya Nair")
        self.assertEqual([c["name"] for c in res["candidates"]], ["Priya Nair"])

    def test_nonsense_returns_no_matches(self):
        self.assertEqual(agent.tool_search_candidates(self.ctx, text="zzzqqq")["result"], "NO_MATCHES")


class CitationNormaliseTests(TestCase):
    def test_sloppy_citations_become_chips(self):
        seed()
        c = Candidate.objects.get(email="priya.nair@example.com")
        llm = fake_llm([call("get_candidate", {"candidate_id": c.id}), {"content": f"Priya [ C{c.id} ] and again [Source: C{c.id}]."}])
        out = agent.chat(User.objects.get(username="recruiter"), "tell me about priya", llm=llm)
        self.assertEqual(out["answer"], f"Priya [C{c.id}] and again [C{c.id}].")
        self.assertEqual([s["id"] for s in out["sources"]], [f"C{c.id}"])
