"use strict";

const menu = document.querySelector(".menu");
const nav = document.getElementById("nav");
function toggleMenu(open) {
  nav.classList.toggle("open", open);
  menu.setAttribute("aria-expanded", String(open));
}
menu.addEventListener("click", () => toggleMenu(!nav.classList.contains("open")));
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) toggleMenu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && nav.classList.contains("open")) {
    toggleMenu(false);
    menu.focus();
  }
});

for (const group of document.querySelectorAll("[data-switch]")) {
  const controls = group.querySelectorAll(".choices button");
  function select(button) {
    for (const item of controls) {
      const id = item.getAttribute("aria-controls");
      item.setAttribute("aria-pressed", String(item === button));
      document.getElementById(id).hidden = item !== button;
      const picture = group.querySelector('[data-for="' + id + '"]');
      if (picture) picture.hidden = item !== button;
    }
  }
  for (const item of controls) item.addEventListener("click", () => select(item));
  select(controls[0]);
}

const copy = document.querySelector(".copy");
const copyLabel = copy.querySelector("span");
let resetLabel;
copy.addEventListener("click", async () => {
  const commands = copy.parentElement.querySelector("code");
  try {
    await navigator.clipboard.writeText(commands.textContent);
    copyLabel.textContent = "已複製";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(commands);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copyLabel.textContent = "請手動複製";
  }
  clearTimeout(resetLabel);
  resetLabel = setTimeout(() => { copyLabel.textContent = "複製"; }, 2500);
});

const checks = document.querySelector(".checks");
function countChecked() {
  const total = checks.querySelectorAll("input").length;
  const done = checks.querySelectorAll("input:checked").length;
  checks.querySelector("output").value = "已核對 " + done + " / " + total;
}
checks.addEventListener("change", countChecked);
window.addEventListener("pageshow", countChecked);

const viewer = document.getElementById("viewer");
if (typeof viewer.showModal === "function") {
  const enlarged = new Image();
  viewer.append(enlarged);
  for (const link of document.querySelectorAll(".shot")) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      enlarged.src = link.href;
      enlarged.alt = link.querySelector("img").alt;
      viewer.showModal();
    });
  }
  viewer.querySelector("button").addEventListener("click", () => viewer.close());
  viewer.addEventListener("click", event => {
    if (event.target === viewer) viewer.close();
  });
}

document.documentElement.classList.add("enhanced");

const links = Array.from(nav.querySelectorAll("a"));
function currentSection() {
  const active = links.findLast(link => document.querySelector(link.hash).getBoundingClientRect().top <= 130);
  for (const link of links) {
    if (link === active) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}
window.addEventListener("scroll", currentSection, { passive: true });
currentSection();
