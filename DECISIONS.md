# Decisions

Each choice, the alternatives, and why.

---

## 1. The rules come from the official document

**Chose:** every limit points at a page of the Unified Building Bye-Laws for Delhi 2016, with the exact words.
**Alternatives:** type the rules in by hand, or ask a model what the law says. My first version had typed rules that nobody had checked.
**Why:** a model can remember a number that was never in the law. And a number without a source cannot be checked by anyone.

---

## 2. AI suggests the place, code checks the words

**Chose:** three steps.
1. `find` searches the document, and the model points at the line with the limit. It also shows every other limit that could fit.
2. The page itself is read, and the rule goes into `rules/delhi.yaml`. The model never writes there.
3. `verify` checks that each quote is really on its page, and that each number is in the quote. No AI.

**Alternatives:** let the model fill in the rules on its own.
**Why:** the model is not reliable enough for law. It found 18 of 26 limits, and gave a number for all 4 limits that the law does not have. The document also has more than one answer: a staircase is 1.0 m in a house, and 1.5 m in a block of flats. Somebody has to know which one applies. No architect has confirmed the rules here yet.

The PDF is downloaded from the government site and checked by its fingerprint (SHA-256). If the document changes, the tool stops, because the rules may be out of date.

---

## 3. Tables are read by column

**Chose:** pdfplumber reads the lines of a table, and every value gets the heading of its column: "dwelling unit above 50 sq.m: Width 2.4m".
**Alternatives:** use the plain text of the page. I tried this first.
**Why:** in plain text, the two columns of Table 7.1 become one line. The model then kept taking the first column, which is for smaller homes.

---

## 4. The limit can depend on the drawing

**Chose:** code measures the plot first, and then picks the row of the setback table.
**Alternatives:** one fixed setback.
**Why:** that is how the law works. A house on a 200 sq.m plot needs 3 m in front. On 600 sq.m it needs 6 m.

---

## 5. Code measures, AI looks

**Chose:** sizes come from the CAD file, with plain code. A vision model only gets questions such as "is there a north sign?".
**Alternatives:** send a picture of the page to a model and ask for everything. My first version did this.
**Why:** a CAD file stores every line with exact coordinates. A model looking at a picture estimates. In the sample plans, the difference between 2.99 m and 3.00 m is about one pixel.

---

## 6. Three answers, not two

**Chose:** pass, fail, or cannot tell.
**Alternatives:** only report the problems that were found.
**Why:** if a tool lists only problems, then "nobody checked the stairs" looks the same as "the stairs are fine". A missing layer, no units, a room without a name, or a model that fails all give "cannot tell".

---

## 7. Code points, the model looks

**Chose:** code finds each room in the CAD file, cuts it out and zooms in. The model answers yes, no or not sure. Code turns that into pass or fail.
**Alternatives:** ask the model where the problem is. My first version did, and turned a wrong answer into cell A1.
**Why:** code already knows the exact place. The model gets one easy question instead of three hard ones.

---

## 8. An open-source model on my own computer

**Chose:** Qwen 3.5 with 4 billion parameters, through Ollama, on a laptop graphics card with 8 GB.
**Alternatives:** a paid model.
**Why:** it costs nothing, and the drawing never leaves the computer. That matters, because a drawing shows somebody's home. A bigger model would probably be better at the law part, so the model is one setting.

---

## 9. pypdfium2 and pdfplumber for PDF files

**Alternatives:** PyMuPDF, which I used in the first version.
**Why:** PyMuPDF has the AGPL licence, which asks much more of anyone who builds on this code. These two have permissive licences that fit with MIT.

---

## 10. Rooms are found by filling them, like paint

**Chose:** code closes the door and window gaps, then fills outward from each room name until it meets a wall. It does this for each floor on the sheet.
**Alternatives:** need a "ROOM" layer with a closed outline. My first version did, and real drawings almost never have one.
**Why:** architects draw walls and write names. If the fill leaks into another room or to the outside, the answer is "cannot tell".

---

## 11. The stated units are not trusted

**Chose:** compare the file's units with the size of the door swings and the space between room names. For a PDF, work out the scale from the sizes written on the page.
**Alternatives:** believe the units saved in the file.
**Why:** real files often say inches when the drawing is in millimetres. A wrong unit makes every size wrong.

---

## 12. Written size and measured size must agree

**Chose:** if a room says 3.0 x 4.0 m but the walls measure something else, and that changes the answer, the result is "cannot tell" with both sizes shown.
**Alternatives:** always believe the walls, or always believe the text.
**Why:** one of them is wrong, and only the architect knows which.

---

## 13. The DWG converter stays outside this repo

**Chose:** the tool calls a converter that you install yourself (`DWG2DXF`).
**Alternatives:** ship LibreDWG with the code.
**Why:** LibreDWG has the GPL licence, and this repo is MIT.

---

## 14. Drawing mistakes are counted apart from broken rules

**Chose:** an outline that does not close, a wall on layer 0 and a line drawn twice go in their own list, in blue.
**Alternatives:** put them with the issues, or ignore them.
**Why:** they break no law, so they must not look like it. But they make other programs read the drawing wrong, and the architect wants to know.
