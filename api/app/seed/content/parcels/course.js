// The smallest possible SCORM 1.2 course: find the LMS, report, finish.
"use strict";
let lms = null;
for (let w = window, i = 0; i < 10 && !lms; i++, w = w.parent) {
  lms = w.API || null;
  if (w === w.parent) break;
}
const began = Date.now();
if (lms) lms.LMSInitialize("");

function report(values) {
  if (!lms) return;
  for (const [name, value] of Object.entries(values)) lms.LMSSetValue(name, value);
  lms.LMSCommit("");
}

window.addEventListener("pagehide", () => {
  if (!lms) return;
  const s = Math.round((Date.now() - began) / 1000);
  const two = (n) => String(n).padStart(2, "0");
  lms.LMSSetValue("cmi.core.session_time", `${two(Math.floor(s / 3600))}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`);
  lms.LMSFinish("");
});

document.querySelector("#read")?.addEventListener("click", (e) => {
  report({ "cmi.core.lesson_status": "completed" });
  document.querySelector("#said").textContent = "Saved. Go on to the next part.";
  e.target.disabled = true;
});

for (const button of document.querySelectorAll("[data-right]")) {
  button.addEventListener("click", () => {
    const right = button.dataset.right === "yes";
    report({ "cmi.core.score.raw": right ? "100" : "0", "cmi.core.lesson_status": right ? "passed" : "failed" });
    document.querySelector("#said").textContent = right
      ? "Correct. Leave it, photograph it and call your hub."
      : "This one is safe to take. Look at the others again.";
  });
}
