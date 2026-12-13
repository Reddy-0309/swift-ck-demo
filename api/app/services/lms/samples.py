# ruff: noqa: E501
"""Small, original sample packages: used to seed the demo and to test the player end to end.

Each one is a real package in its standard, built in memory, so uploading it exercises the same
code as a client's own authoring-tool export. All text is synthetic demonstration content.
"""

from __future__ import annotations

import io
import json
import zipfile
from html import escape

_STYLE = """
body{font:16px/1.5 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1b2430}
main{max-width:640px;margin:0 auto;padding:28px 20px}
h1{font-size:22px;margin:0 0 6px} p{margin:8px 0}
.card{background:#fff;border:1px solid #dde2e8;border-radius:10px;padding:20px;margin-top:16px}
button{font:inherit;padding:9px 16px;border-radius:8px;border:1px solid #1d4ed8;background:#1d4ed8;color:#fff;cursor:pointer}
button.alt{background:#fff;color:#1d4ed8} label{display:block;margin:8px 0}
small{color:#5b6573}
"""


def _slides(title: str, slides: list[tuple[str, str]], question: dict, finish_js: str) -> str:
    pages = "".join(
        f'<section class="card slide" hidden><h1>{escape(h)}</h1><p>{escape(b)}</p></section>'
        for h, b in slides
    )
    options = "".join(
        f'<label><input type="radio" name="q" value="{i}"> {escape(o)}</label>'
        for i, o in enumerate(question["options"])
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title>
<style>{_STYLE}</style></head><body><main>
<small>{escape(title)} — synthetic demonstration content</small>
{pages}
<section class="card slide" hidden><h1>Check your understanding</h1><p>{escape(question["prompt"])}</p>{options}</section>
<section class="card slide" hidden id="done"><h1>All done</h1><p id="msg"></p></section>
<p><button id="next">Next</button></p>
<script>
var slides=[].slice.call(document.querySelectorAll(".slide")),i=0,btn=document.getElementById("next");
var right={question["answer"]};
function show(){{slides.forEach(function(s,n){{s.hidden=n!==i}});
  btn.textContent=i===slides.length-2?"Finish":"Next";btn.hidden=i===slides.length-1;}}
btn.onclick=function(){{
  if(i===slides.length-2){{var c=document.querySelector("input[name=q]:checked");
    if(!c){{alert("Choose an answer first");return;}}
    var ok=Number(c.value)===right; i++; show(); finish(ok);}}
  else{{i++;show();}}}};
function finish(ok){{ {finish_js} }}
show();
</script></main></body></html>"""


_QUESTION = {
    "prompt": "A guide on screen is marked as withdrawn. What should you do?",
    "options": [
        "Follow it anyway; it was fine yesterday",
        "Stop and ask your supervisor for the current guide",
        "Make up your own steps",
    ],
    "answer": 1,
}

_SLIDES = [
    (
        "Why approved guidance matters",
        "On the job, you work from the guide your organisation has approved, not from memory.",
    ),
    (
        "Checking it is current",
        "Look for the effective date and the approved label before you start a task.",
    ),
]


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


def scorm12(title: str = "Safe start: sample SCORM 1.2 module") -> bytes:
    js = """
    var api=window.API; api.LMSInitialize("");
    api.LMSSetValue("cmi.core.score.min","0");api.LMSSetValue("cmi.core.score.max","100");
    api.LMSSetValue("cmi.core.score.raw",ok?"100":"0");
    api.LMSSetValue("cmi.core.lesson_status",ok?"passed":"failed");
    api.LMSSetValue("cmi.core.session_time","00:03:10");
    api.LMSCommit("");api.LMSFinish("");
    document.getElementById("msg").textContent=ok?"Well done. Your result was saved.":"Not quite. Open the module to try again.";"""
    manifest = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="sck-sample-12" version="1" xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
 xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
 <metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
 <organizations default="org1"><organization identifier="org1"><title>{escape(title)}</title>
  <item identifier="i1" identifierref="r1"><title>{escape(title)}</title></item></organization></organizations>
 <resources><resource identifier="r1" type="webcontent" adlcp:scormtype="sco" href="index.html">
  <file href="index.html"/></resource></resources></manifest>"""
    return _zip({"imsmanifest.xml": manifest, "index.html": _slides(title, _SLIDES, _QUESTION, js)})


def scorm2004(title: str = "Reading the label: sample SCORM 2004 module") -> bytes:
    js = """
    var api=window.API_1484_11; api.Initialize("");
    api.SetValue("cmi.score.min","0");api.SetValue("cmi.score.max","100");
    api.SetValue("cmi.score.raw",ok?"100":"0");api.SetValue("cmi.score.scaled",ok?"1":"0");
    api.SetValue("cmi.completion_status","completed");
    api.SetValue("cmi.success_status",ok?"passed":"failed");
    api.SetValue("cmi.session_time","PT3M20S");
    api.Commit("");api.Terminate("");
    document.getElementById("msg").textContent=ok?"Well done. Your result was saved.":"Not quite. Open the module to try again.";"""
    manifest = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="sck-sample-2004" version="1" xmlns="http://www.imsglobal.org/xsd/imscp_v1p1"
 xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_v1p3">
 <metadata><schema>ADL SCORM</schema><schemaversion>2004 4th Edition</schemaversion></metadata>
 <organizations default="org1"><organization identifier="org1"><title>{escape(title)}</title>
  <item identifier="i1" identifierref="r1"><title>{escape(title)}</title></item></organization></organizations>
 <resources><resource identifier="r1" type="webcontent" adlcp:scormType="sco" href="index.html">
  <file href="index.html"/></resource></resources></manifest>"""
    return _zip({"imsmanifest.xml": manifest, "index.html": _slides(title, _SLIDES, _QUESTION, js)})


def scorm12_multi(title: str = "Working safely: sample SCORM 1.2 course with two lessons") -> bytes:
    """A package with two launchable units, each reporting on its own."""
    js = """
    var api=window.API; api.LMSInitialize("");
    api.LMSSetValue("cmi.core.score.raw",ok?"100":"0");
    api.LMSSetValue("cmi.core.lesson_status",ok?"passed":"failed");
    api.LMSCommit("");api.LMSFinish("");
    document.getElementById("msg").textContent=ok?"Well done. Your result was saved.":"Not quite. Open the module to try again.";"""
    parts = [
        ("Lesson 1: before you start", "lesson1.html"),
        ("Lesson 2: on the floor", "lesson2.html"),
    ]
    items = "".join(
        f'<item identifier="i{n}" identifierref="r{n}"><title>{escape(t)}</title></item>'
        for n, (t, _) in enumerate(parts, 1)
    )
    res = "".join(
        f'<resource identifier="r{n}" type="webcontent" adlcp:scormtype="sco" href="{h}">'
        f'<file href="{h}"/></resource>'
        for n, (_, h) in enumerate(parts, 1)
    )
    manifest = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="sck-sample-multi" version="1" xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
 xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
 <metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
 <organizations default="org1"><organization identifier="org1"><title>{escape(title)}</title>
  {items}</organization></organizations><resources>{res}</resources></manifest>"""
    files = {"imsmanifest.xml": manifest}
    for t, h in parts:
        files[h] = _slides(t, _SLIDES, _QUESTION, js)
    return _zip(files)


_XAPI_JS = """
    var q=new URLSearchParams(location.search), ep=q.get("endpoint"), actor=JSON.parse(q.get("actor")||"{}");
    var act=q.get("activity_id")||"https://example.org/activity/sample";
    function send(verb,extra){
      var s={actor:actor,verb:{id:"http://adlnet.gov/expapi/verbs/"+verb},object:{id:act,objectType:"Activity"}};
      if(extra)s.result=extra;
      return fetch(ep+"statements",{method:"POST",headers:{"Content-Type":"application/json","X-Experience-API-Version":"1.0.3"},body:JSON.stringify(s)});}
    send(ok?"passed":"failed",{success:ok,completion:true,score:{scaled:ok?1:0}})
      .then(function(){return send("completed",{completion:true})})
      .then(function(){document.getElementById("msg").textContent=ok?"Well done. Your result was saved.":"Not quite. Open the module to try again."});"""


def xapi(title: str = "Escalation basics: sample xAPI activity") -> bytes:
    activity = "https://example.org/sck/sample/xapi"
    tincan = f"""<?xml version="1.0" encoding="utf-8"?>
<tincan xmlns="http://projecttincan.com/tincan.xsd"><activities>
 <activity id="{activity}" type="http://adlnet.gov/expapi/activities/course">
  <name>{escape(title)}</name><description lang="en-US">Synthetic demonstration content.</description>
  <launch lang="en-us">index.html</launch></activity></activities></tincan>"""
    return _zip({"tincan.xml": tincan, "index.html": _slides(title, _SLIDES, _QUESTION, _XAPI_JS)})


def cmi5(title: str = "Handover notes: sample cmi5 course") -> bytes:
    activity = "https://example.org/sck/sample/cmi5"
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<courseStructure xmlns="https://w3id.org/xapi/profiles/cmi5/v1/CourseStructure.xsd">
 <course id="https://example.org/sck/sample/cmi5/course"><title><langstring lang="en-US">{escape(title)}</langstring></title>
  <description><langstring lang="en-US">Synthetic demonstration content.</langstring></description></course>
 <au id="{activity}" moveOn="CompletedOrPassed" launchMethod="AnyWindow">
  <title><langstring lang="en-US">{escape(title)}</langstring></title>
  <description><langstring lang="en-US">One assignable unit.</langstring></description>
  <url>index.html</url></au></courseStructure>"""
    js = (
        "var q0=new URLSearchParams(location.search);"
        "fetch(q0.get('fetch'),{method:'POST'}).then(function(r){return r.json()}).then(function(){"
        + _XAPI_JS
        + "});"
    )
    return _zip({"cmi5.xml": xml, "index.html": _slides(title, _SLIDES, _QUESTION, js)})


SAMPLES = {
    "scorm12": scorm12,
    "scorm12_multi": scorm12_multi,
    "scorm2004": scorm2004,
    "xapi": xapi,
    "cmi5": cmi5,
}


def manifest_summary(data: bytes) -> str:
    """Handy when debugging: what the package declares."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return json.dumps(sorted(zf.namelist()))
