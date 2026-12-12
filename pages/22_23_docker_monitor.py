"""M23：docker-monitor 公开只读展示页。"""

import streamlit as st

from utils.styles import load_css
from utils.ui_theme import render_home_link


st.set_page_config(
    page_title="M23 · docker-monitor",
    page_icon="📡",
    layout="wide",
)
render_home_link()
st.markdown(f"<style>{load_css('showcase.css')}</style>", unsafe_allow_html=True)
st.title("M23 · docker-monitor")

st.markdown(
    """
    <div class="showcase">
      <section class="showcase-intro">
        <div class="showcase-kicker">M23 · DOCKER MONITOR</div>
        <h2>本机 Docker 常驻任务合集</h2>
        <p>三个容器共用同一条钉钉。TrendRadar 是热点主雷达；另外两个在 github.com/yaoy2/docker-monitor。本页只展示有什么、做什么。</p>
      </section>

      <div class="showcase-grid">
        <article class="m23-task">
          <small>trendradar · 8080</small>
          <h3>TrendRadar</h3>
          <p>热点主雷达。按关键词采集并推钉钉，配置和报告给另外两个任务只读挂载。标题带 TrendRadar 才能被机器人收下。</p>
          <div class="showcase-tags">
            <span>09:30</span>
            <span>14:00</span>
            <span>17:00</span>
          </div>
        </article>
        <article class="m23-task">
          <small>aihot-push · 8091</small>
          <h3>AIHOT 增量</h3>
          <p>跟随 TrendRadar 窗口读取 AIHOT 增量精选，过滤后发钉钉。不复制全库，只保存游标和去重状态。</p>
          <div class="showcase-tags">
            <span>09:30</span>
            <span>14:00</span>
            <span>17:00</span>
          </div>
        </article>
        <article class="m23-task">
          <small>gpu-watch · 8093</small>
          <h3>德亚显卡报价</h3>
          <p>Amazon.de 自营 Prime / TUF / PNY 的 5080、5090，各报最低 3 条。不要 Slim、EVO。先报欧元标价，再折合人民币。</p>
          <div class="showcase-tags">
            <span>09:00</span>
            <span>21:00</span>
          </div>
        </article>
      </div>

      <div class="showcase-note">
        <b>德亚报价怎么显示</b>
        <span>先报 Amazon.de 欧元标价，再折合人民币：¥ ≈ € × 1.13 × 7.79 + 150。7.79 是欧元兑人民币购物折算价。</span>
      </div>

      <div class="m23-boundary"><b>只读展示：</b>本页不联网、不启容器、不读本机状态、不发钉钉。标题带 TrendRadar 才能被同一条机器人收下。真实监控 pull github.com/yaoy2/docker-monitor 后在本机 Docker 跑。</div>
    </div>
    """,
    unsafe_allow_html=True,
)
