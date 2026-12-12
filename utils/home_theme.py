import streamlit as st

from utils.styles import load_theme_css


HOME_THEME_VERSION = 5


def apply_home_theme() -> None:
    css = load_theme_css("home_theme.css")
    st.markdown(f"<style>\n{css}\n</style>", unsafe_allow_html=True)
