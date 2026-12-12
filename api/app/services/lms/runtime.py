# ruff: noqa: E501  (the injected JavaScript shim is kept compact)
"""Running hosted content: signed launch tokens and the SCORM API that talks to the server.

Content is served from an opaque origin (sandboxed), so it cannot read the learner's session.
It authenticates with a short-lived token in the URL, and reaches the server through an API object
this module injects into each HTML page, so SCORM content works unchanged.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings
from app.core.security import AuthError

LAUNCH_ISSUER = "swift-ck-lms"
LAUNCH_TTL = timedelta(hours=8)


def issue_launch_token(attempt_id: str, user_id: str, tenant_id: str) -> str:
    now = datetime.now(UTC)
    payload = {
        "iss": LAUNCH_ISSUER,
        "att": attempt_id,
        "sub": user_id,
        "tenant": tenant_id,
        "iat": int(now.timestamp()),
        "exp": int((now + LAUNCH_TTL).timestamp()),
    }
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


def read_launch_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=["HS256"],
            issuer=LAUNCH_ISSUER,
            options={"require": ["exp", "att", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError("This launch link has expired. Open the lesson again.") from exc


# --------------------------------------------------------------------------- SCORM API shim

_SHIM = r"""
(function(){
  var C=window.__SCK||{}, d=C.cmi||{}, init=false, fin=false, err="0", dirty=false;
  function post(final){
    try{fetch(C.track,{method:"POST",keepalive:true,mode:"cors",
      headers:{"Content-Type":"text/plain"},body:JSON.stringify({cmi:d,final:!!final})})
      .catch(function(){});}catch(e){}
    try{parent.postMessage({sck:"progress",final:!!final},"*");}catch(e){}
    dirty=false;
  }
  function count(prefix){var n=-1,re=new RegExp("^"+prefix.replace(/\./g,"\\.")+"\\.(\\d+)\\.");
    for(var k in d){var m=re.exec(k);if(m&&+m[1]>n)n=+m[1];}return n+1;}
  function get(k){
    if(/\._count$/.test(k))return String(count(k.replace(/\._count$/,"")));
    if(/\._children$/.test(k))return "";
    return Object.prototype.hasOwnProperty.call(d,k)?String(d[k]):"";
  }
  function set(k,v){d[k]=String(v);dirty=true;return "true";}
  function mk(names,notInit,ok){
    var o={};
    o[names.init]=function(){if(init&&!fin){err=ok.already;return "false";}init=true;fin=false;err="0";
      return "true";};
    o[names.fin]=function(){if(!init){err=notInit;return "false";}post(true);fin=true;init=false;err="0";return "true";};
    o[names.get]=function(k){if(!init){err=notInit;return "";}err="0";return get(k);};
    o[names.set]=function(k,v){if(!init){err=notInit;return "false";}err="0";return set(k,v);};
    o[names.commit]=function(){if(!init){err=notInit;return "false";}err="0";post(false);return "true";};
    o[names.lastErr]=function(){return err;};
    o[names.errStr]=function(c){return c==="0"||c===0?"No error":"General error";};
    o[names.diag]=function(){return "";};
    return o;
  }
  window.API=mk({init:"LMSInitialize",fin:"LMSFinish",get:"LMSGetValue",set:"LMSSetValue",
    commit:"LMSCommit",lastErr:"LMSGetLastError",errStr:"LMSGetErrorString",diag:"LMSGetDiagnostic"},"301",{already:"101"});
  window.API_1484_11=mk({init:"Initialize",fin:"Terminate",get:"GetValue",set:"SetValue",
    commit:"Commit",lastErr:"GetLastError",errStr:"GetErrorString",diag:"GetDiagnostic"},"122",{already:"103"});
  window.addEventListener("pagehide",function(){if(init&&dirty)post(false);});
})();
"""

_HEAD = re.compile(rb"<head[^>]*>", re.IGNORECASE)


def inject_shim(html: bytes, *, track_url: str, cmi: dict) -> bytes:
    """Put the SCORM API object at the top of an HTML page, with the learner's saved state."""
    config = json.dumps({"track": track_url, "cmi": cmi}).replace("</", "<\\/")
    tag = f"<script>window.__SCK={config};{_SHIM}</script>".encode()
    match = _HEAD.search(html)
    if match:
        return html[: match.end()] + tag + html[match.end() :]
    return tag + html


# --------------------------------------------------------------------------- data model mapping


def initial_cmi(saved: dict, *, learner_id: str, learner_name: str) -> dict:
    """What the content sees on launch: identity, plus anything it saved last time."""
    cmi = {
        "cmi.core.student_id": learner_id,
        "cmi.core.student_name": learner_name,
        "cmi.learner_id": learner_id,
        "cmi.learner_name": learner_name,
        "cmi.core.credit": "credit",
        "cmi.credit": "credit",
        "cmi.core.lesson_mode": "normal",
        "cmi.mode": "normal",
        "cmi.core.lesson_status": "not attempted",
        "cmi.completion_status": "unknown",
        "cmi.success_status": "unknown",
        "cmi.core.entry": "ab-initio",
        "cmi.entry": "ab-initio",
    }
    keep = {k: v for k, v in saved.items() if not k.endswith((".session_time", "session_time"))}
    cmi.update(keep)
    if (
        saved.get("cmi.suspend_data")
        or saved.get("cmi.core.lesson_location")
        or saved.get("cmi.location")
    ):
        cmi["cmi.core.entry"] = "resume"
        cmi["cmi.entry"] = "resume"
    return cmi


_ISO = re.compile(r"^P(?:\d+Y)?(?:\d+M)?(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$")


def session_seconds(value: str | None) -> int:
    """SCORM 1.2 ``HHHH:MM:SS.SS`` or SCORM 2004 ``PT#H#M#S`` to whole seconds."""
    if not value:
        return 0
    value = value.strip()
    if value.startswith("P"):
        m = _ISO.match(value)
        if not m:
            return 0
        days, hours, minutes, seconds = (float(x or 0) for x in m.groups())
        return int(days * 86400 + hours * 3600 + minutes * 60 + seconds)
    parts = value.split(":")
    try:
        if len(parts) == 3:
            return int(float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2]))
    except ValueError:
        return 0
    return 0


def _num(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def outcome_from_cmi(cmi: dict) -> dict:
    """Status and percent score from either SCORM data model (1.2 or 2004)."""
    status = (cmi.get("cmi.core.lesson_status") or "").lower()
    completion = (cmi.get("cmi.completion_status") or "").lower()
    success = (cmi.get("cmi.success_status") or "").lower()
    raw = _num(cmi.get("cmi.core.score.raw") or cmi.get("cmi.score.raw"))
    lo = _num(cmi.get("cmi.core.score.min") or cmi.get("cmi.score.min")) or 0.0
    hi = _num(cmi.get("cmi.core.score.max") or cmi.get("cmi.score.max")) or 100.0
    scaled = _num(cmi.get("cmi.score.scaled"))
    score: float | None = None
    if scaled is not None:
        score = max(0.0, min(100.0, scaled * 100))
    elif raw is not None and hi > lo:
        score = max(0.0, min(100.0, (raw - lo) / (hi - lo) * 100))
    if success == "passed" or status == "passed":
        result = "passed"
    elif success == "failed" or status == "failed":
        result = "failed"
    elif completion == "completed" or status in {"completed", "browsed"}:
        result = "completed"
    elif completion in {"incomplete", "not attempted"} or status in {"incomplete"}:
        result = "incomplete"
    else:
        result = "incomplete"
    # In SCORM 2004 a passed learner may not have been marked complete; passing is enough.
    return {
        "status": result,
        "score": round(score, 1) if score is not None else None,
        "seconds": session_seconds(cmi.get("cmi.core.session_time") or cmi.get("cmi.session_time")),
    }
