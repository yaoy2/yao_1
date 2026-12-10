"""Shared presentation for password gates. Individual pages own authentication."""

from contextlib import contextmanager
from html import escape

import streamlit as st


_GATE_CSS = """
<style>
.st-key-auth-gate-card {
    max-width: 420px;
    margin: clamp(1.5rem, 8vh, 4.5rem) auto 0;
    padding: 1.4rem;
    border: 1px solid var(--colors-hairline);
    border-radius: var(--rounded-lg);
    background: var(--colors-surface-paper);
    box-shadow: 0 8px 28px rgba(66, 45, 26, .08);
}
.st-key-auth-gate-card [data-testid="stForm"] { padding: 0; box-shadow: none; }
.auth-gate-meta { display: flex; align-items: center; gap: .65rem; }
.auth-gate-lock {
    width: 2rem; height: 2rem; padding: .45rem;
    border-radius: var(--rounded-sm);
    background: var(--colors-primary-soft); color: var(--colors-primary);
}
.auth-gate-meta code {
    background: transparent; color: var(--colors-ink-muted-48); padding: 0;
    font: .75rem var(--font-mono); font-variant-numeric: lining-nums tabular-nums;
}
[data-testid="stMain"] .auth-gate-title { margin: .55rem 0 .15rem; padding: 0; }
.auth-gate-note, .auth-gate-footer { color: var(--colors-ink-muted-48); font-size: .82rem; }
.auth-gate-footer { border-top: 1px solid var(--colors-hairline); padding-top: .55rem; }
</style>
"""
_LOCK = (
    '<svg class="auth-gate-lock" viewBox="0 0 16 16" fill="none" stroke="currentColor" '
    'stroke-width="1.4" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5 7V5a3 3 0 0 1 6 0v2M3.5 7h9v7h-9z"/></svg>'
)


@contextmanager
def auth_gate_card(
    *, code: str, title: str, note: str = "", badge: str = "PRIVATE",
    footer: str = "仅本次会话有效 · 回车快捷提交",
):
    st.markdown(_GATE_CSS, unsafe_allow_html=True)
    with st.container(key="auth-gate-card"):
        note_html = f'<div class="auth-gate-note">{escape(note)}</div>' if note else ""
        st.markdown(
            f'<div class="auth-gate-meta">{_LOCK}<code>{escape(code)} · {escape(badge)}</code></div>'
            f'<h1 class="auth-gate-title">{escape(title)}</h1>{note_html}',
            unsafe_allow_html=True,
        )
        yield
        if footer:
            st.markdown(f'<div class="auth-gate-footer">{escape(footer)}</div>', unsafe_allow_html=True)
