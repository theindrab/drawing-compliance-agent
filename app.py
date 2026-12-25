"""The same check as a web page: streamlit run app.py"""

import tempfile
from pathlib import Path

import streamlit as st

from drawing_check.check import check, grouped, save
from drawing_check.look import MODELS
from drawing_check.models import load_rules

HERE = Path(__file__).parent
rules = load_rules(HERE / "rules" / "delhi.yaml")
by_id = {r.id: r for r in rules}
SAMPLES = sorted(p.name for p in (HERE / "samples").iterdir() if p.suffix in (".dxf", ".pdf"))
TITLES = {"fail": "Issues", "cannot_tell": "Could not be checked", "pass": "Passed"}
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


st.set_page_config(page_title="Drawing check", layout="wide")
st.title("Drawing check")
st.caption(
    "Code finds every floor in the file and measures it. AI only looks at what code cannot measure. The rules come from the Unified Building Bye-Laws for Delhi 2016, and each one shows its page and exact words. Later changes are not included."
)
upload = st.file_uploader("Your drawing. It can have many pages and many floors.", type=["dxf", "dwg", "pdf", "png", "jpg", "jpeg"])
sample = None
if not upload:  # nothing is checked until somebody picks a file, so an example can never be taken for your own drawing
    with st.expander("No drawing at hand? Try a made-up example"):
        sample = st.selectbox("Example", SAMPLES, index=None, placeholder="Choose an example")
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

st.subheader(f"Your file: {name}" if upload else f"Made-up example: {name}")
columns = st.columns(6)
columns[0].metric("Floors or plans found", len(result.marked))
for column, (status, title) in zip(columns[1:], TITLES.items()):
    column.metric(title, sum(f.status == status for f in result.findings))
columns[4].metric("Drawing mistakes", len(result.faults))
columns[5].download_button(
    "Download the PDF report", report, file_name=f"{Path(name).stem}-report.pdf", mime="application/pdf", type="primary"
)
if result.left_out:
    with st.expander(f"In the file, but not checked ({len(result.left_out)})"):
        st.write("\n".join(f"- {n}" for n in result.left_out))

red = lambda floor: sum(f.status == "fail" and f.page == floor for f in result.findings)
for tab, (floor, image) in zip(st.tabs([f"{f} ({red(f)})" for f in result.marked]), result.marked.items()):
    picture, details = tab.columns([3, 2])
    picture.image(image, caption=floor)
    if floor in result.notes:
        details.info(result.notes[floor])
    where = lambda f: f" Look at {', '.join(f.cells[:4])}." if f.cells else ""
    for f in (f for f in result.findings if f.page == floor and f.status == "fail"):
        rule = by_id[f.rule_id]
        words = (f.quote or rule.quotes[0]).replace("*", r"\*")
        details.error(f'**{f.rule_id}** {f.note}{where(f)}\n\n{rule.clause}, page {rule.page}: *"{words}"*')
    for f in (f for f in result.faults if f.page == floor):
        details.info(f"**{f.rule_id}** {f.note}{where(f)}\n\nA mistake in how the file was drawn. It breaks no law.")
    for status in ("cannot_tell", "pass"):
        chosen = [f for f in result.findings if f.page == floor and f.status == status]
        if chosen:
            with details.expander(f"{TITLES[status]} ({len(chosen)})"):
                st.markdown("\n".join(f"- **{ids}** {f.note}" for ids, f in grouped(chosen)))
