import streamlit as st
import requests
import time
import os
import re
from datetime import datetime, timezone

st.set_page_config(
    page_title="Autonomous Research Assistant",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for modern dark SaaS aesthetic
st.markdown("""
<style>
    .stApp { background-color: #0f1117; }
    .dark-card {
        background: #1a1d27;
        border: 1px solid #2d3142;
        border-radius: 12px;
        padding: 1.2rem 1.5rem;
        margin-bottom: 1rem;
    }
    .status-pill {
        display: inline-block;
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 600;
        letter-spacing: 0.5px;
    }
    .status-pending { background: #2d3142; color: #a0a4b8; }
    .status-running { background: #1e3a5f; color: #60a5fa; }
    .status-awaiting { background: #3b2f1e; color: #fbbf24; }
    .status-completed { background: #1e3b2f; color: #34d399; }
    .status-failed { background: #3b1e1e; color: #f87171; }
    .stButton > button {
        border-radius: 8px;
        transition: all 0.2s ease;
    }
    .stButton > button:hover {
        transform: translateY(-1px);
        box-shadow: 0 4px 12px rgba(99, 102, 241, 0.3);
    }
    .report-body {
        line-height: 1.7;
        font-size: 1.05rem;
    }
    .stSidebar button { width: 100%; }
</style>
""", unsafe_allow_html=True)

st.title("🤖 Autonomous Research Assistant Crew")
st.divider()

# Backend configuration
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

# Sidebar for session history
st.sidebar.title("📚 Research History")
sessions = []
try:
    sessions = requests.get(f"{BACKEND_URL}/sessions", timeout=10).json()
except Exception:
    pass

for s in sessions:
    status_emoji = "✅" if s['status'] == 'completed' else "⏳"
    if st.sidebar.button(f"{status_emoji} {s['topic'][:20]}...", key=f"h_{s['id']}", use_container_width=True):
        st.session_state.session_id = s['id']
        st.rerun()

if st.sidebar.button("➕ New Investigation", use_container_width=True):
    st.session_state.session_id = None
    st.rerun()

# Logic
if st.session_state.get("session_id") is None:
    st.header("🔍 Start New Investigation")
    topic = st.text_input("Enter your research topic:", placeholder="e.g., Quantum Computing Trends 2026")
    if st.button("🚀 Initiate Mission"):
        if topic:
            r = requests.post(f"{BACKEND_URL}/sessions", json={"topic": topic}, timeout=10)
            st.session_state.session_id = r.json()["id"]
            st.rerun()
        else:
            st.warning("Please enter a topic.")
else:
    session_id = st.session_state.session_id
    data = requests.get(f"{BACKEND_URL}/sessions/{session_id}", timeout=10).json()
    status = data['status']

    st.header(f"Investigation: {data['topic']}")

    # Timer calculation
    created_at = data.get('created_at')
    completed_at = data.get('completed_at')
    if isinstance(created_at, str):
        created_at = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
    if isinstance(completed_at, str):
        completed_at = datetime.fromisoformat(completed_at.replace('Z', '+00:00'))

    if status in ("completed", "failed") and completed_at:
        delta = completed_at - created_at if created_at else None
        timer_str = f"⏱️ Completed in: {int(delta.total_seconds() // 60):02d}m {int(delta.total_seconds() % 60):02d}s" if delta else "⏱️ --"
    elif created_at:
        now = datetime.now(timezone.utc)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        delta = now - created_at
        timer_str = f"⏱️ Elapsed: {int(delta.total_seconds() // 60):02d}m {int(delta.total_seconds() % 60):02d}s"
    else:
        timer_str = "⏱️ --"

    # 3-column metrics header
    status_class = {
        "pending": "status-pending",
        "researching": "status-running",
        "awaiting_approval": "status-awaiting",
        "writing": "status-running",
        "completed": "status-completed",
        "failed": "status-failed",
    }.get(status, "status-pending")

    col_status, col_timer, col_action = st.columns([1, 1, 1])
    with col_status:
        st.markdown(f'<span class="status-pill {status_class}">{status.upper()}</span>', unsafe_allow_html=True)
    with col_timer:
        st.markdown(f"**{timer_str}**")
    with col_action:
        output_path = f"output/session_{session_id}.md"
        if status == "completed" and os.path.exists(output_path):
            with open(output_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            # Exclude raw URLs in References section from word count
            body_only = re.split(r'\n#{2,3}\s*References', content, flags=re.IGNORECASE)[0]
            word_count = len(re.sub(r'https?://\S+', '', body_only).split())
            st.markdown(f"📄 **{word_count} words**")
            st.download_button("📥 Download Literature Review", content, file_name="literature_review.md", use_container_width=True)

    # Live Logging & Document Stream
    log_file = "output/crew_execution.log"

    if status == "completed":
        with st.expander("📝 Execution Logs", expanded=False):
            if os.path.exists(log_file):
                with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                    logs = f.read()
                st.code(logs[-3000:], language="text")
            else:
                st.write("No logs available.")
        if os.path.exists(output_path):
            with open(output_path, "r", encoding="utf-8", errors="replace") as f:
                streamed_content = f.read()
            st.markdown(f'<div class="report-body">{streamed_content}</div>', unsafe_allow_html=True)
    else:
        col1, col2 = st.columns([1, 2.2])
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
        sources = requests.get(f"{BACKEND_URL}/sessions/{session_id}/sources", timeout=10).json()
        if not sources:
            st.error("⚠️ No sources found. The search returned zero valid results. Please try a different topic.")
        else:
            approved_ids = []
            for s in sources:
                if st.checkbox(f"{s['title']} ({s['url']})", value=True, key=s['id']):
                    approved_ids.append(s['id'])

            c1, c2 = st.columns(2)
            with c1:
                if st.button("🚀 Finalize & Synthesize", use_container_width=True):
                    requests.post(f"{BACKEND_URL}/sessions/{session_id}/approve", json={"approved_source_ids": approved_ids, "rejected_source_ids": []}, timeout=10)
                    st.rerun()
            with c2:
                if st.button("🔄 Reload / Search Different Sources", use_container_width=True):
                    requests.post(f"{BACKEND_URL}/sessions/{session_id}/reload", timeout=10)
                    st.rerun()
    elif status not in ("completed", "failed"):
        time.sleep(5)
        st.rerun()