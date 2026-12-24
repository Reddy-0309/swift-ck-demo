// The quarterly report. All text of the client comes from `data` as strings, never as markup.
#let data = json(bytes(sys.inputs.data))
#let o = data.overview
#let muted = rgb("#4a5a66")
#let rule = rgb("#c9d2d8")

#set document(title: "Training report, " + data.quarter + ", " + data.organisation, author: "Swift Platform")
#set text(
  font: (
    "Noto Sans", "Noto Sans Kannada", "Noto Sans Devanagari", "Noto Sans Tamil", "Noto Sans Telugu",
    "Noto Sans Malayalam", "Noto Sans Bengali", "Cairo",
  ),
  size: 10pt, lang: "en",
)
#set page(
  paper: "a4", margin: (x: 2cm, y: 2.2cm),
  footer: context [
    #set text(size: 8pt, fill: muted)
    #data.quarter. Made on #data.made_on. #h(1fr) #counter(page).display("1 of 1", both: true)
  ],
)
#set par(leading: 0.8em, spacing: 1.1em)
#show title: set text(size: 22pt)
#show heading.where(level: 1): set text(size: 16pt)
#show heading.where(level: 2): set text(size: 12pt)
#show heading.where(level: 3): set text(size: 10pt)
#show heading: set block(above: 1.6em, below: 0.9em, sticky: true)
#set table(stroke: (x: none, y: 0.5pt + rule), inset: (x: 5pt, y: 6pt), align: (x, _) => if x == 0 { start } else { end })
#show table.cell.where(y: 0): set text(size: 8.5pt, weight: "bold")

// Text in the language it was written in, so that a screen reader says it correctly.
#let said(body, language) = text(lang: language, dir: if language == "ar" { rtl } else { ltr }, body)
#let hidden = text(fill: muted)[hidden]
#let figure-of(value, unit: "") = if value == none { hidden } else { str(value) + unit }
#let meaning(title, key, all) = block(text(size: 8.5pt, fill: muted, strong(title + ": ") + all.at(key)))
#let numbers(..pairs) = table(
  columns: (1fr, auto),
  table.header([Figure], [Value]),
  ..pairs.pos().map(((name, value)) => (name, value)).flatten(),
)
#let signs = (too_easy: "Almost everybody is right", too_hard: "Few are right", misleading: "May mislead")
#let reasons = (
  NO_APPROVED_MATCH: "No approved guide",
)

#title[Training report]
#text(size: 14pt)[#data.organisation, #data.quarter]

#block[From #data.first to #data.until. Made on #data.made_on.]

= How to read this report

#block[
  The report counts what people did in this quarter. It has four levels: what people thought of the
  training, what they learned, what they do at work, and what the business measures.
]
#block[
  *What it cannot say.* There is no comparison group. Other things changed in the same time, so a
  figure that moved after a training does not prove that the training moved it. The number of people
  stands next to each result. Read small numbers with care.
]
#meaning("Period", "period", o.definitions)
#meaning("Hidden", "hidden", o.definitions)
#block(text(size: 8.5pt, fill: muted)[
  *Comments* from surveys are not in this file, because people sometimes write names in them.
  Courses that nobody started or finished in the quarter have no chapter.
])

= Overview

== Courses
#if o.courses.len() == 0 [No course is published yet.] else {
  table(
    columns: (1fr, auto, auto, auto, auto),
    table.header([Course], [Started], [Completed], [Survey rating], [Points gained]),
    ..o.courses.map(c => (
      said(c.title, c.language),
      figure-of(c.started),
      figure-of(c.completed),
      if c.rating == none [no figure] else { figure-of(c.rating, unit: " / 5") },
      if c.gain == none [no figure] else { (if c.gain > 0 { "+" } else { "" }) + str(c.gain) },
    )).flatten(),
  )
}
#meaning("Started", "started", o.definitions)
#meaning("Completed", "completed", o.definitions)
#meaning("Survey", "survey", o.definitions)
#meaning("Before and after", "gain", o.definitions)

== Guidance at work
#numbers(([Requests answered], str(o.answered)), ([Requests without an answer], str(o.unanswered)))
#meaning("Guidance", "answers", o.definitions)

#if o.needs.len() > 0 {
  heading(level: 3)[What people did not find]
  table(
    columns: (1fr, 1fr, auto, auto),
    table.header([Looked for], [Why there was no answer], [Language], [Requests]),
    ..o.needs.map(n => (
      if n.about == "" [Typed questions] else { n.about },
      reasons.at(n.reason, default: lower(n.reason.replace("_", " "))),
      n.language,
      figure-of(n.times),
    )).flatten(),
  )
  meaning("Not found", "needs", o.definitions)
}

// One figure over twelve months. The table holds every value, so the line is only decoration.
#let trend(k) = {
  let vs = k.values.map(v => v.value)
  let low = calc.min(0, ..vs)
  let high = calc.max(0, ..vs)
  if vs.len() > 1 and high > low {
    let at(m) = int(m.slice(0, 4)) * 12 + int(m.slice(5, 7))
    let first = at(k.values.first().month)
    let span = calc.max(1, at(k.values.last().month) - first)
    let place-of(v) = ((at(v.month) - first) / span * 100%, (high - v.value) / (high - low) * 2.2cm)
    pdf.artifact(block(width: 100%, height: 2.6cm, inset: (y: 0.2cm), {
      place(line(start: (0%, high / (high - low) * 2.2cm), length: 100%, stroke: 0.5pt + rule))
      for (a, b) in k.values.zip(k.values.slice(1)) {
        // A month that nobody measured breaks the line.
        if at(b.month) - at(a.month) == 1 {
          place(line(start: place-of(a), end: place-of(b), stroke: 1.5pt + rgb("#005387")))
        }
      }
    }))
  }
}

#for r in data.courses {
  pagebreak(weak: true)
  let own(body) = said(body, r.language)
  let explain(title, key) = meaning(title, key, r.definitions)
  heading(level: 1, own(r.title))
  numbers(([Started], figure-of(r.started)), ([Completed], figure-of(r.completed)))
  if r.departments.len() > 0 {
    table(
      columns: (1fr, auto),
      table.header([Department], [Completed]),
      ..r.departments.map(d => (if d.name == none [No department] else { d.name }, figure-of(d.people))).flatten(),
    )
    explain("By department", "departments")
  }

  heading(level: 2)[Reaction: what people thought]
  if r.survey.len() == 0 [This course has no survey.]
  for q in r.survey {
    heading(level: 3, own(q.text))
    if q.kind == "text" or q.answers == 0 {
      block[Answers: #figure-of(q.answers)]
    } else {
      block[Answers: #figure-of(q.answers). Average: #figure-of(q.mean, unit: " / 5").]
      table(
        columns: (auto, 1fr, 1fr, 1fr, 1fr, 1fr),
        table.header([Rating], [1], [2], [3], [4], [5]),
        [Answers], ..q.spread.map(n => figure-of(n)),
      )
    }
  }
  explain("Survey", "survey")

  heading(level: 2)[Learning: what people know]
  if r.gain.people == 0 [Nobody finished both a quiz before the training and one after it.] else {
    numbers(
      ([People], figure-of(r.gain.people)),
      ([Average before], figure-of(r.gain.before, unit: "%")),
      ([Average after], figure-of(r.gain.after, unit: "%")),
    )
  }
  explain("Before and after", "gain")
  if r.items.len() > 0 {
    table(
      columns: (1fr, auto, auto, auto, auto),
      table.header([Question], [Answers], [Right], [Separates], [To check]),
      ..r.items.map(i => (
        [#own(i.prompt) \ #text(size: 8pt, fill: muted)[#own(i.step), version #i.version]],
        figure-of(i.answers),
        figure-of(i.right, unit: "%"),
        if i.separates == none [no figure] else { str(i.separates) },
        if i.signs.len() == 0 [nothing] else { i.signs.map(s => signs.at(s)).join(", ") },
      )).flatten(),
    )
    explain("Quiz questions", "items")
  }

  heading(level: 2)[Behaviour: what people do at work]
  if r.observed.len() == 0 [No checklist belongs to this course.]
  for list in r.observed {
    heading(level: 3, said(list.title, list.language))
    let share(people, value) = if people == 0 [no figure] else { figure-of(value, unit: "%") }
    table(
      columns: (1fr, auto, auto, auto, auto),
      table.header([Looked for], [People before], [Did it before], [People after], [Did it after]),
      ..list.items.map(x => (
        said(x.text, list.language),
        figure-of(x.people_before),
        share(x.people_before, x.before),
        figure-of(x.people_after),
        share(x.people_after, x.after),
      )).flatten(),
    )
  }
  explain("Seen at work", "observed")
  if r.transfer.guides > 0 {
    numbers(
      ([People], figure-of(r.transfer.people)),
      ([Used a guide before], figure-of(r.transfer.used_before)),
      ([Used a guide after], figure-of(r.transfer.used_after)),
    )
    explain("Guides used", "transfer")
  }

  heading(level: 2)[Results: what the business measures]
  if r.kpis.len() == 0 [No business figure belongs to this course.]
  for k in r.kpis {
    heading(level: 3)[#k.name (#k.unit), #if k.better == "up" [higher is better] else [lower is better]]
    if k.values.len() == 0 [No values in these 12 months.] else {
      trend(k)
      table(
        columns: (1fr, auto),
        table.header([Month], [Value]),
        ..k.values.map(v => (v.month.slice(0, 7), str(v.value))).flatten(),
      )
    }
  }
  explain("Business figures", "kpis")
}
