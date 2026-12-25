// A tax invoice, or its credit note. All text comes from `data` as strings, never as markup.
#let data = json(bytes(sys.inputs.data))
#let muted = rgb("#4a5a66")
#let rule = rgb("#c9d2d8")

#set document(title: data.title + " " + data.code, author: data.seller.legal_name)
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
    #data.title #data.code #h(1fr) #counter(page).display("1 of 1", both: true)
  ],
)
#set par(leading: 0.7em, spacing: 1em)
#show title: set text(size: 20pt)
#show heading: set text(size: 10pt)
#show heading: set block(above: 1.4em, below: 0.7em, sticky: true)
#set table(stroke: (x: none, y: 0.5pt + rule), inset: (x: 5pt, y: 6pt))

#title(data.title)

#let facts(..pairs) = table(
  columns: (4.6cm, 1fr), stroke: none, inset: (x: 0pt, y: 2.5pt),
  ..pairs.pos().filter(p => p.at(1) != "").map(((name, value)) => (text(fill: muted, name), strong(value))).flatten(),
)

#facts(
  ("Number", data.code), ("Date", data.date), ("Pay by", data.due), ("For invoice", data.for_invoice),
  ("Reason", data.reason), ("Your order", data.order), ("Our quotation", data.quotation),
  ("Place of supply", data.buyer.state), ("Reverse charge", "No"),
)

#let party(who) = [
  #strong(who.legal_name) \
  #who.address \
  #who.state \
  GSTIN: #if who.gstin == none [not registered] else { who.gstin }
]

= From
#party(data.seller)

= To
#party(data.buyer)

= Service
#table(
  columns: (1fr, auto, auto),
  align: (x, _) => if x == 0 { start } else { end },
  table.header([*Description*], [*SAC*], [*Amount (₹)*]),
  [#data.description #if data.period != "" [\ #data.period]], data.sac, data.taxable,
)
#table(
  columns: (1fr, auto),
  align: (x, _) => if x == 0 { start } else { end },
  table.header([*Sum*], [*Amount (₹)*]),
  [Taxable value], data.taxable,
  ..data.taxes.map(((name, share, amount)) => (name + " at " + share, amount)).flatten(),
  strong("Total"), strong(data.total),
)

#if data.for_invoice == "" [
  = Pay to
  #facts(
    ("Account holder", data.seller.bank.holder), ("Bank", data.seller.bank.name),
    ("Account number", data.seller.bank.account), ("IFSC", data.seller.bank.ifsc),
  )
]

#v(1.5em)
For #data.seller.legal_name \
#data.seller.signatory, authorised signatory
