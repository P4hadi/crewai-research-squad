import streamlit as st
import requests
import time
import os

st.set_page_config(
    page_title="Autonomous Research Assistant",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.title("🤖 Autonomous Research Assistant Crew")
st.divider()

# Sidebar for session history
st.sidebar.title("📚 Research History")
sessions = []
try:
    sessions = requests.get("http://localhost:8000/sessions", timeout=10).json()
except: pass

for s in sessions:
    status_emoji = "✅" if s['status'] == 'completed' else "⏳"
    if st.sidebar.button(f"{status_emoji} {s['topic'][:20]}...", key=f"h_{s['id']}"):
        st.session_state.session_id = s['id']
        st.rerun()

if st.sidebar.button("➕ New Investigation"):
    st.session_state.session_id = None
    st.rerun()

# Logic
if st.session_state.get("session_id") is None:
    st.header("🔍 Start New Investigation")
    topic = st.text_input("Enter your research topic:", placeholder="e.g., Quantum Computing Trends 2026")
    if st.button("🚀 Initiate Mission"):
        if topic:
            r = requests.post("http://localhost:8000/sessions", json={"topic": topic}, timeout=10)
            st.session_state.session_id = r.json()["id"]
            st.rerun()
        else:
            st.warning("Please enter a topic.")
else:
    session_id = st.session_state.session_id
    data = requests.get(f"http://localhost:8000/sessions/{session_id}", timeout=10).json()
    status = data['status']

    st.header(f"Investigation: {data['topic']}")
    st.write(f"Current Status: **{status.upper()}**")

    # Live Logging & Streaming Preview
    log_file = "output/crew_execution.log"
    output_path = f"output/session_{session_id}.md"

    col1, col2 = st.columns([1, 1])

    with col1:
        with st.expander("📝 Live Execution Logs", expanded=True):
            if os.path.exists(log_file):
                with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                    logs = f.read()
                st.code(logs[-3000:], language="text")
            else:
                st.write("Awaiting logs...")

    with col2:
        with st.expander("⚡ Live Document Stream", expanded=True):
            if os.path.exists(output_path):
                with open(output_path, "r", encoding="utf-8", errors="replace") as f:
                    streamed_content = f.read()
                st.markdown(streamed_content)
            else:
                st.info("Document drafting stream will appear here once the Writer agent begins synthesis...")

    if status == "awaiting_approval":
        st.warning("⚖️ **Action Required**: Approve sources.")
        sources = requests.get(f"http://localhost:8000/sessions/{session_id}/sources").json()
        approved_ids = []
        for s in sources:
            if st.checkbox(f"{s['title']} ({s['url']})", value=True, key=s['id']):
                approved_ids.append(s['id'])
        if st.button("🚀 Finalize & Synthesize"):
            requests.post(f"http://localhost:8000/sessions/{session_id}/approve", json={"approved_source_ids": approved_ids, "rejected_source_ids": []})
            st.rerun()
    elif status == "completed":
        st.success("✨ Synthesis Complete!")
        if os.path.exists(output_path):
            with open(output_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            st.download_button("📥 Download Literature Review", content, file_name="literature_review.md")
    else:
        time.sleep(3)
        st.rerun()
