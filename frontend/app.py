import json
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
    .stSidebar button { width: 100%; }
</style>
""", unsafe_allow_html=True)

st.title("🤖 Autonomous Research Assistant Crew")
st.divider()

# Backend configuration
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

# Sidebar for session history
st.sidebar.title("📚 Research History")

# Move "New Investigation" to the TOP
if st.sidebar.button("➕ New Investigation", use_container_width=True):
    st.session_state.session_id = None
    st.rerun()

st.sidebar.divider()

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

# Logic
if st.session_state.get("session_id") is None:
    st.header("🔍 Start New Investigation")
    topic = st.text_input("Enter your research topic:", placeholder="e.g., Quantum Computing Trends 2026")
    if st.button("🚀 Initiate Mission"):
        if topic:
            try:
                response = requests.post(f"{BACKEND_URL}/sessions", json={"topic": topic}, timeout=20)
                response.raise_for_status()
                session_id = response.json()["id"]
            except requests.exceptions.Timeout:
                st.error("The server took too long to respond. Check Research History before trying again.")
            except requests.exceptions.RequestException:
                st.error("Could not start the investigation. Check the backend connection and try again.")
            else:
                st.session_state.session_id = session_id
                st.rerun()
        else:
            st.warning("Please enter a topic.")
else:
    session_id = st.session_state.session_id
    try:
        resp = requests.get(f"{BACKEND_URL}/sessions/{session_id}", timeout=10)
        if resp.status_code != 200:
            st.error(f"⚠️ Backend returned HTTP {resp.status_code} for session {session_id}.\n\n{resp.text[:500]}")
            st.stop()
        data = resp.json()
    except requests.exceptions.RequestException as e:
        st.error(f"⚠️ Could not reach backend at {BACKEND_URL}:\n\n{e}")
        st.stop()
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
        # Render the report from the API response (source of truth), NOT a local file path,
        # which may be missing or stale inside the frontend container (Session 36 blank bug).
        report_content = data.get("final_report") or ""
        review = data.get("claim_verification") or {}
        state = review.get("review_status", "review_unavailable")
        if status == "completed" and report_content.strip():
            # Exclude raw URLs in References section from word count
            body_only = re.split(r'\n#{2,3}\s*References', report_content, flags=re.IGNORECASE)[0]
            word_count = len(re.sub(r'https?://\S+', '', body_only).split())
            st.markdown(f"📄 **{word_count} words**")
            col_dl1, col_dl2, col_dl3 = st.columns(3)
            with col_dl1:
                draft_md = f"<!-- review_status: {state} -->\n\n{report_content}"
                st.download_button("📄 MD", draft_md, file_name="review.md", use_container_width=True)
            with col_dl2:
                bib_path = output_path.replace(".md", ".bib")
                if os.path.exists(bib_path):
                    with open(bib_path, "r", encoding="utf-8", errors="replace") as f:
                        bib_content = f.read()
                    st.download_button("📚 Bib", bib_content, file_name="refs.bib", use_container_width=True)
                else:
                    st.button("📚 Bib", disabled=True, use_container_width=True)
            with col_dl3:
                if st.button("📑 PDF", use_container_width=True):
                    try:
                        pdf_resp = requests.get(f"{BACKEND_URL}/sessions/{session_id}/export/pdf", timeout=30)
                        if pdf_resp.status_code == 200:
                            st.download_button(
                                "📄 Click to Save PDF", pdf_resp.content,
                                file_name=f"session_{session_id}_report.pdf",
                                mime="application/pdf", use_container_width=True,
                            )
                        else:
                            st.error(f"⚠️ PDF export failed (HTTP {pdf_resp.status_code}): {pdf_resp.text[:200]}")
                    except requests.exceptions.RequestException as e:
                        st.error(f"⚠️ Could not reach backend for PDF export:\n\n{e}")

    # Live Logging & Document Stream
    log_file = "output/crew_execution.log"

    if status == "completed":
        # Integrity dashboard (2B): deterministic metrics computed by the backend from final_report
        metrics = data.get("integrity_metrics") or {}
        if metrics:
            grounding_label = "✅ PASS" if metrics.get("grounding_status") == "PASS" else "⚠️ CHECK"
            m1, m2, m3, m4 = st.columns(4)
            with m1:
                st.metric("Grounding Check", grounding_label)
            with m2:
                pct = metrics.get("citation_coverage_pct", 0)
                pct_str = f"{pct:g}%" if isinstance(pct, float) else f"{pct}%"
                st.metric(
                    "Citation Coverage",
                    f"{metrics.get('sections_cited', 0)}/{metrics.get('total_sections', 0)} ({pct_str})",
                )
            with m3:
                st.metric(
                    "Verified Sources",
                    f"{metrics.get('verified_sources_count', 0)}/{metrics.get('total_approved_sources', 0)} URLs",
                )
            with m4:
                st.metric("Body Word Count", f"{metrics.get('body_word_count', 0)} words")
            st.write("---")
        with st.expander("Semantic Claim Verification", expanded=status == "completed" and state != "completed"):
            if state == "completed":
                st.success("Review completed")
            elif state == "needs_review":
                st.warning("Needs review")
            elif status == "completed":
                st.warning("Review unavailable")
            else:
                st.info("Waiting for a draft.")
            if review.get("score") is not None:
                st.metric("Evidence review", f"{review['score']:g}/10")
            if review.get("message"):
                st.caption(review["message"])
            if status == "completed":
                metadata = {key: review.get(key) for key in ("score", "finding_count", "diagnostics")}
                metadata["review_status"] = state
                if metadata["diagnostics"]:
                    st.json(metadata["diagnostics"])
                st.download_button("Download review metadata", json.dumps(metadata, indent=2),
                                   file_name=f"session_{session_id}_review.json", mime="application/json")
            for i, claim in enumerate(review.get("flagged_claims", []), 1):
                source = claim.get("cited_source")
                label = f"Source [{source}]" if source else "Uncited approval"
                with st.popover(f"{i}. {label} - {claim.get('check_type', 'Evidence check')}"):
                    st.text(claim["sentence"])
                    st.text(claim["issue"])
                    st.text(claim["evidence_excerpt"])
        with st.expander("📝 Execution Logs", expanded=False):
            if os.path.exists(log_file):
                with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                    logs = f.read()
                st.code(logs[-3000:], language="text")
            else:
                st.write("No logs available.")
        if status == "completed":
            # Render from the API final_report (source of truth), not a local file path.
            report_content = data.get("final_report") or ""
            if report_content.strip():
                # Strip leading H1 title line (since UI already shows st.header above)
                clean_report = re.sub(r'^\s*#\s+[^\n]+\n*', '', report_content)
                st.markdown(clean_report)
            else:
                # Legacy fallback: still try the local file if the DB has nothing.
                if os.path.exists(output_path):
                    with open(output_path, "r", encoding="utf-8", errors="replace") as f:
                        streamed_content = f.read()
                    clean_streamed = re.sub(r'^\s*#\s+[^\n]+\n*', '', streamed_content)
                    st.markdown(clean_streamed)
                else:
                    st.error("⚠️ Report content is missing. Please reload or re-run the investigation.")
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
            minimum = sources[0].get("min_sources", 5)
            maximum = sources[0].get("max_sources", 10)
            stronger = sum(s.get("authority_tier", "").startswith(("Tier 1", "Tier 2")) for s in sources)
            st.caption(f"{len(sources)} curated sources, including {stronger} institutional or research sources")
            approved_ids = []
            for s in sources:
                tier = s.get("authority_tier", "Tier 3: Secondary")
                label = f"**{tier}** {s['title']} ({s['url']})"

                if s.get("link_status") == "bot_blocked":
                    label += " (automated access blocked)"
                elif s.get("link_status") == "unreachable_transient":
                    label += " (temporarily unreachable)"

                if st.checkbox(label, value=True, key=s['id']):
                    approved_ids.append(s['id'])

            st.markdown(f"**Selected {len(approved_ids)} of {minimum}\u2013{maximum} target sources**")
            if 0 < len(approved_ids) < minimum:
                st.caption("With a smaller selection the Writer must cite every approved source.")
            elif len(approved_ids) > maximum:
                st.warning(f"Choose at most {maximum} sources.")

            st.write("---")
            special_instructions = st.text_area(
                "💡 **Special Instructions for Writer (Optional)**:",
                placeholder="e.g., Focus heavily on the Indian market context, or emphasize environmental sustainability implications...",
                help="These instructions will be directly injected into the Writer agent's prompt to customize the output report focus."
            )

            c1, c2 = st.columns(2)
            with c1:
                if st.button("🚀 Finalize & Synthesize", use_container_width=True,
                             disabled=not 1 <= len(approved_ids) <= maximum):
                    approval = requests.post(
                        f"{BACKEND_URL}/sessions/{session_id}/approve",
                        json={
                            "approved_source_ids": approved_ids,
                            "rejected_source_ids": [s["id"] for s in sources if s["id"] not in approved_ids],
                            "special_instructions": special_instructions if special_instructions.strip() else None
                        },
                        timeout=10
                    )
                    if approval.ok:
                        st.rerun()
                    else:
                        st.error(f"Source approval failed (HTTP {approval.status_code}).")
            with c2:
                if st.button("🔄 Reload / Search Different Sources", use_container_width=True):
                    requests.post(f"{BACKEND_URL}/sessions/{session_id}/reload", timeout=10)
                    st.rerun()
    elif status not in ("completed", "failed"):
        time.sleep(5)
        st.rerun()