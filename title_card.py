import base64

import streamlit as st

_HTML = """
<script>
(() => {
  // Streamlit reruns this on every click, so only build the card once.
  if (window.__cgCardMade) return;
  window.__cgCardMade = true;

  const card = document.createElement("div");
  card.style.cssText = "position:fixed;inset:0;z-index:1000000;cursor:grab;" +
    "background:#0a0b10 url(data:image/jpeg;base64,__IMG__) center/cover no-repeat;" +
    "touch-action:none;user-select:none";

  const hint = document.createElement("div");
  hint.textContent = "HOLD & DRAG UP";
  hint.style.cssText = "position:absolute;bottom:24px;width:100%;text-align:center;" +
    "color:#e8e8e8;font:14px monospace;letter-spacing:4px";
  card.appendChild(hint);
  document.body.appendChild(card);

  let startY = null;
  let moved = 0;

  const open = () => {
    card.style.transition = "transform .45s ease";
    card.style.transform = "translateY(-100%)";
    setTimeout(() => card.remove(), 500);
  };

  card.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    startY = e.clientY;
    moved = 0;
    card.setPointerCapture(e.pointerId);
    card.style.transition = "none";
    card.style.cursor = "grabbing";
  });

  card.addEventListener("pointermove", (e) => {
    if (startY === null) return;
    moved = Math.max(0, startY - e.clientY);
    card.style.transform = `translateY(${-moved}px)`;
  });

  const release = () => {
    if (startY === null) return;
    startY = null;
    card.style.cursor = "grab";
    if (moved > window.innerHeight * 0.25) return open();
    card.style.transition = "transform .3s ease";
    card.style.transform = "translateY(0)";
  };
  card.addEventListener("pointerup", release);
  card.addEventListener("pointercancel", release);
})();
</script>
"""


def show_title_card(image_path="assets/title_card.jpg"):
    with open(image_path, "rb") as file:
        image = base64.b64encode(file.read()).decode()
    st.html(_HTML.replace("__IMG__", image), unsafe_allow_javascript=True)
