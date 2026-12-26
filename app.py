"""The same check as a web page: streamlit run app.py"""

import tempfile
from pathlib import Path

import streamlit as st

from drawing_check import cards
from drawing_check.check import check, grouped, save
from drawing_check.look import MODELS
from drawing_check.models import load_rules

HERE = Path(__file__).parent
rules = load_rules(HERE / "rules" / "delhi.yaml")
by_id = {r.id: r for r in rules}
SAMPLES = sorted(p.name for p in (HERE / "samples").iterdir() if p.suffix in (".dxf", ".pdf"))
WHO = {"local": "Free AI on this computer", "none": "No AI", "claude": "Claude (costs money)"}


@st.cache_data(show_spinner=False, max_entries=5)
def run(name: str, data: bytes, model: str):
    """Cached, so opening another floor or downloading the report does not check everything again."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"drawing{Path(name).suffix.lower()}"
        path.write_bytes(data)
        result = check(path, rules, MODELS[model]())
        report = Path(folder) / "report"
        return result, save(result, report, name, rules).read_bytes()


st.set_page_config(page_title="Drawing Compliance Agent", page_icon="📐", layout="wide")
st.html(cards.STYLE)
st.html(cards.hero(rules))
upload = st.file_uploader("Your drawing. It can have many pages and many floors.", type=["dxf", "dwg", "pdf", "png", "jpg", "jpeg"])
sample = None
if not upload:  # nothing is checked until somebody picks a file, so an example can never be taken for your own drawing
    sample = st.selectbox("No drawing at hand? Try a made-up example", SAMPLES, index=None, placeholder="Choose an example")
if not (upload or sample):
    st.info("Add your drawing above. Nothing has been checked yet.")
    st.stop()
with st.expander("Settings"):
    model = st.radio("Who looks for the north sign and for rooms without a name?", list(WHO), format_func=WHO.get, horizontal=True)

name = upload.name if upload else sample
place = st.empty()
try:
    with place, st.spinner(f"Checking {name}, floor by floor..."):
        result, report = run(name, upload.getvalue() if upload else (HERE / "samples" / sample).read_bytes(), model)
except (ValueError, OSError, ImportError) as error:
    st.error(f"Could not check {name}: {error}")
    st.stop()

st.html(cards.summary(name, bool(upload), result))
st.download_button("Download the PDF report", report, file_name=f"{Path(name).stem}-report.pdf", mime="application/pdf", type="primary")
st.html('<div class="dc dc-h">How this drawing was checked</div>' + cards.steps(result.steps))

red = lambda floor: sum(f.status == "fail" and f.page == floor for f in result.findings)
tabs = st.tabs([*(f"{f} ({red(f)})" for f in result.marked), "All rules", "All measurements"])
for tab, (floor, image) in zip(tabs, result.marked.items()):
    picture, details = tab.columns([5, 6], gap="medium")
    picture.image(image, width="stretch")
    picture.html(cards.LEGEND)
    if floor in result.notes:
        picture.info(result.notes[floor])
    issues = [
        cards.alert(f, by_id[f.rule_id], result.crops.get(i))
        for i, f in enumerate(result.findings)
        if f.page == floor and f.status == "fail"
    ]
    issues += [cards.fault(f, result.fault_crops.get(i)) for i, f in enumerate(result.faults) if f.page == floor]
    details.html(f'<div class="dc">{"".join(issues) or "No issues were found on this floor."}</div>')
    for status in ("cannot_tell", "pass"):
        chosen = [f for f in result.findings if f.page == floor and f.status == status]
        if chosen:
            with details.expander(f"{cards.TITLES[status]} ({len(chosen)})"):
                st.html(cards.lines(grouped(chosen), status))

with tabs[-2]:
    st.html(cards.matrix(result, rules))
    if result.left_out:
        st.html('<div class="dc dc-h">In the file, but not checked</div>')
        st.text("\n".join(result.left_out))
with tabs[-1]:
    sizes = [f for f in result.findings if f.value is not None]
    table = [
        {
            "Floor": f.page,
            "Rule": f.rule_id,
            "What": f.what.replace("m2", "m²"),
            "Measured": f.value,
            "Needed": f.need,
            "Unit": f.unit.replace("m2", "m²"),
            "Spare": f.value - f.need,
            "Result": cards.TITLES[f.status],
        }
        for f in sizes
    ]
    number = st.column_config.NumberColumn(format="%.2f")
    st.dataframe(
        table, width="stretch", hide_index=True, height="content", column_config=dict.fromkeys(("Measured", "Needed", "Spare"), number)
    )
