(function () {
  const $ = (s) => document.querySelector(s);
  const box = $("#chat"), log = $("#chat-log"), input = $("#chat-input");
  let history = [];

  $("#chat-toggle").onclick = () => { box.hidden = false; $("#chat-toggle").hidden = true; input.focus(); };
  $("#chat-close").onclick = () => { box.hidden = true; $("#chat-toggle").hidden = false; };

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function render(text, sources) {
    const ids = new Set((sources || []).map((s) => s.id));
    let h = esc(text).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
    return h.replace(/\[(C\d+|J\d+|D\d+#\d+|P)\]/g, (m, id) => (ids.has(id) ? '<span class="cite">' + id + "</span>" : ""));
  }

  function add(cls, html) {
    const d = document.createElement("div");
    d.className = "msg " + cls;
    d.innerHTML = html;
    log.appendChild(d);
    log.scrollTop = log.scrollHeight;
    return d;
  }

  function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": window.CSRF },
      body: JSON.stringify(body || {}),
    });
  }

  function proposalCard(p) {
    const el = document.createElement("div");
    el.className = "proposal";
    const label = p.field.replace(/_/g, " ");
    el.innerHTML =
      "<b>Proposed change (not applied yet)</b><br>" + esc(p.candidate) + ": " + esc(label) + "<br>" +
      '<span class="muted">' + esc(p.old_value || "(empty)") + "</span> to <b>" + esc(p.new_value) + "</b>" +
      (p.reason ? '<br><span class="muted">' + esc(p.reason) + "</span>" : "") +
      '<div class="row"><button class="btn ok">Confirm</button><button class="btn alt no">Dismiss</button></div>';
    const finish = (cls, msg) => {
      el.classList.add(cls);
      el.innerHTML = "<b>" + msg + "</b><br>" + esc(p.candidate) + ": " + esc(label) + " = " + esc(p.new_value);
    };
    el.querySelector(".ok").onclick = async () => {
      const r = await post(window.URLS.confirm.replace("ID", p.id));
      const j = await r.json();
      if (r.ok) {
        finish("done", "Applied");
        if (/^\/(candidates\/?)?$/.test(location.pathname) || /^\/candidates\/\d+\/$/.test(location.pathname)) setTimeout(() => location.reload(), 900);
      } else {
        finish("failed", "Not applied: " + esc(j.result || j.error || "refused"));
      }
    };
    el.querySelector(".no").onclick = async () => { await post(window.URLS.reject.replace("ID", p.id)); el.remove(); };
    return el;
  }

  async function ask(q) {
    add("user", esc(q));
    const prior = history.slice();
    history.push({ role: "user", content: q });
    const wait = add("bot", "Thinking...");
    try {
      const r = await post(window.URLS.chat, { message: q, history: prior });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || "Request failed");
      wait.innerHTML = render(j.answer, j.sources);
      if (j.sources && j.sources.length) {
        const s = document.createElement("div");
        s.className = "sources";
        s.innerHTML = "<b>Sources</b>" + j.sources.map((x) =>
          '<div><span class="cite">' + esc(x.id) + '</span> <a href="' + esc(x.url) + '">' + esc(x.label) +
          '</a><br><span class="snip">' + esc((x.snippet || "").slice(0, 160)) + "</span></div>").join("");
        wait.appendChild(s);
      }
      (j.proposals || []).forEach((p) => wait.appendChild(proposalCard(p)));
      history.push({ role: "assistant", content: j.answer });
    } catch (e) {
      wait.textContent = "Something went wrong: " + e.message;
    }
    log.scrollTop = log.scrollHeight;
  }

  $("#chat-form").onsubmit = (e) => { e.preventDefault(); const q = input.value.trim(); if (q) { input.value = ""; ask(q); } };
  log.addEventListener("click", (e) => { const b = e.target.closest(".suggest button"); if (b) ask(b.textContent); });
})();
