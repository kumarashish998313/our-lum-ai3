const $ = id => document.getElementById(id);
const form = $("chatForm"), input = $("messageInput"), messagesEl = $("messages");
const welcome = $("welcome"), sendButton = $("sendButton");
let session = null, busy = false;

async function ensureSession() {
  if (session) return session;
  const saved = localStorage.getItem("lum_session");
  if (saved) {
    try {
      const old = JSON.parse(saved);
      if (old.session_id && old.session_token) {
        const check = await fetch("/api/history?session_id=" + encodeURIComponent(old.session_id),
          {headers: {"X-Session-Token": old.session_token}});
        if (check.ok) {
          session = old;
          const data = await check.json();
          data.messages.forEach(m => addMessage(m.role, m.content));
          return session;
        }
      }
    } catch (_) {}
  }
  const response = await fetch("/api/session", {method:"POST"});
  if (!response.ok) throw new Error("Could not create a chat session.");
  session = await response.json();
  localStorage.setItem("lum_session", JSON.stringify(session));
  return session;
}
function addMessage(role, content, extraClass="") {
  welcome.classList.add("hidden");
  const row = document.createElement("div");
  row.className = "message " + role + " " + extraClass;
  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.textContent = role === "user" ? "YOU" : "L";
  const body = document.createElement("div");
  body.className = "message-content";
  const label = document.createElement("div");
  label.className = "message-role";
  label.textContent = role === "user" ? "YOU" : "OUR LUM AI";
  const text = document.createElement("div");
  text.textContent = content || "";
  body.append(label, text);
  row.append(avatar, body);
  messagesEl.append(row);
  row.scrollIntoView({behavior:"smooth", block:"end"});
  return text;
}
function setBusy(value) {
  busy = value;
  sendButton.disabled = value;
  input.disabled = value;
}
async function sendMessage(raw) {
  const message = raw.trim();
  if (!message || busy) return;
  input.value = "";
  input.style.height = "auto";
  addMessage("user", message);
  const output = addMessage("assistant", "", "typing");
  setBusy(true);
  try {
    const s = await ensureSession();
    const response = await fetch("/api/chat/stream", {
      method:"POST",
      headers: {"Content-Type":"application/json", "X-Session-Id":s.session_id,
                "X-Session-Token":s.session_token},
      body:JSON.stringify({message})
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || "Request failed (" + response.status + ")");
    }
    if (!response.body) throw new Error("Streaming is not supported by this browser.");
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream:true});
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";
      for (const event of events) {
        const line = event.split("\n").find(x => x.startsWith("data:"));
        if (!line) continue;
        const data = line.slice(5).trim();
        if (data === "[DONE]") continue;
        try {
          const parsed = JSON.parse(data);
          if (parsed.text) output.textContent += parsed.text;
          if (parsed.error) throw new Error(parsed.error);
        } catch (err) {
          if (err instanceof SyntaxError) continue;
          throw err;
        }
      }
    }
    if (!output.textContent) output.textContent = "No response received. Please try again.";
  } catch (error) {
    output.textContent = error.message || "Something went wrong.";
    output.parentElement.classList.add("error");
  } finally {
    output.parentElement.classList.remove("typing");
    setBusy(false);
    input.focus();
  }
}
form.addEventListener("submit", e => {e.preventDefault(); sendMessage(input.value);});
input.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey) {e.preventDefault(); form.requestSubmit();}
});
input.addEventListener("input", () => {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 180) + "px";
});
document.querySelectorAll("[data-prompt]").forEach(btn => btn.addEventListener("click", () => {
  input.value = btn.dataset.prompt;
  input.focus();
  input.dispatchEvent(new Event("input"));
}));
$("newChat").addEventListener("click", () => {
  session = null;
  localStorage.removeItem("lum_session");
  messagesEl.replaceChildren();
  welcome.classList.remove("hidden");
  $("sidebar").classList.remove("open");
});
$("menuButton").addEventListener("click", () => $("sidebar").classList.toggle("open"));
fetch("/api/health").then(r => r.json()).then(data => {
  $("connectionLabel").textContent = data.ok ? "API connected" : "API unavailable";
}).catch(() => {$("connectionLabel").textContent = "API unavailable";});
