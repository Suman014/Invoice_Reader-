"""Light + dark theme palettes and CSS, swappable at runtime via a sidebar toggle.

Light = the enterprise SaaS direction (white/grey, navy text, blue accent).
Dark  = the original polished dark style. The user picks; we inject the matching CSS.
"""
from __future__ import annotations

LIGHT = {
    "name": "light",
    "app_bg": "#f6f8fb", "sidebar_bg": "#ffffff", "panel": "#ffffff",
    "text": "#0f172a", "muted": "#64748b", "border": "#e5e9f0",
    "primary": "#2563eb", "primary_text": "#ffffff",
    "ok": "#16a34a", "ok_bg": "#eafaf0", "warn": "#d97706", "warn_bg": "#fff7ed",
    "bad": "#dc2626", "bad_bg": "#fef2f2", "na": "#64748b", "na_bg": "#f1f5f9",
    "input_bg": "#ffffff", "shadow": "0 1px 3px rgba(15,23,42,0.08), 0 1px 2px rgba(15,23,42,0.04)",
}

DARK = {
    "name": "dark",
    "app_bg": "#0b1120", "sidebar_bg": "#0d1526", "panel": "#111a2e",
    "text": "#e5edff", "muted": "#8597b5", "border": "rgba(255,255,255,0.08)",
    "primary": "#0ea5e9", "primary_text": "#04121f",
    "ok": "#6ee7b7", "ok_bg": "rgba(16,185,129,0.12)", "warn": "#fcd34d", "warn_bg": "rgba(245,158,11,0.12)",
    "bad": "#fca5a5", "bad_bg": "rgba(239,68,68,0.12)", "na": "#94a3b8", "na_bg": "rgba(148,163,184,0.1)",
    "input_bg": "#0e1830", "shadow": "0 8px 24px rgba(0,0,0,0.3)",
}

PALETTES = {"light": LIGHT, "dark": DARK}


def build_css(theme: str) -> str:
    p = PALETTES.get(theme, LIGHT)
    return f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root {{ --primary:{p['primary']}; --text:{p['text']}; --muted:{p['muted']};
         --border:{p['border']}; --panel:{p['panel']}; }}
[data-testid="stAppViewContainer"] {{ background:{p['app_bg']}; }}
[data-testid="stHeader"] {{ background:transparent; }}
[data-testid="stSidebar"] {{ background:{p['sidebar_bg']}; border-right:1px solid {p['border']}; }}
html, body, [class*="css"] {{ font-family:'Inter', sans-serif; color:{p['text']}; }}
.block-container {{ max-width:960px; padding-top:2rem; padding-bottom:4rem; }}

/* Headings / text */
h1,h2,h3,h4,p,span,label,div {{ color:{p['text']}; }}
.muted {{ color:{p['muted']} !important; }}

/* Brand + nav */
.brand {{ font-size:1.35rem; font-weight:800; color:{p['text']}; letter-spacing:-.01em; }}
.brand .dot {{ color:{p['primary']}; }}
.page-title {{ font-size:1.7rem; font-weight:800; margin:0; }}
.crumb {{ color:{p['muted']}; font-size:.85rem; margin-bottom:.3rem; }}

/* Cards / panels */
.card {{ background:{p['panel']}; border:1px solid {p['border']}; border-radius:14px;
         padding:18px 20px; box-shadow:{p['shadow']}; margin-bottom:14px; }}
.stat {{ background:{p['panel']}; border:1px solid {p['border']}; border-radius:14px; padding:16px 18px;
         box-shadow:{p['shadow']}; }}
.stat .num {{ font-size:1.9rem; font-weight:800; color:{p['text']}; }}
.stat .lbl {{ color:{p['muted']}; font-size:.82rem; font-weight:600; text-transform:uppercase; letter-spacing:.05em; }}
.section-label {{ color:{p['muted']}; font-weight:700; font-size:.8rem; text-transform:uppercase;
                  letter-spacing:.08em; margin:10px 0 4px; }}

/* Inputs */
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input, textarea {{
    background:{p['input_bg']} !important; color:{p['text']} !important;
    border:1px solid {p['border']} !important; border-radius:9px !important; }}
[data-testid="stDataFrame"], [data-testid="stDataEditor"] {{ background:{p['panel']}; border-radius:10px; }}

/* Buttons */
.stButton > button, .stDownloadButton > button {{
    border-radius:10px; font-weight:600; border:1px solid {p['border']}; color:{p['text']};
    background:{p['panel']}; transition:transform .1s ease, box-shadow .2s ease; }}
.stButton > button[kind="primary"] {{ background:{p['primary']}; color:{p['primary_text']}; border:none;
    box-shadow:0 4px 14px rgba(37,99,235,0.25); }}
.stButton > button:hover {{ transform:translateY(-1px); }}

/* Dropzone */
[data-testid="stFileUploaderDropzone"] {{ background:{p['panel']}; border:1.5px dashed {p['border']};
    border-radius:14px; }}

/* Status chips */
.chip {{ display:inline-block; font-size:.68rem; font-weight:700; letter-spacing:.03em;
         padding:2px 9px; border-radius:999px; }}
.chip.ok {{ color:{p['ok']}; background:{p['ok_bg']}; border:1px solid {p['ok']}; }}
.chip.warn {{ color:{p['warn']}; background:{p['warn_bg']}; border:1px solid {p['warn']}; }}
.chip.bad {{ color:{p['bad']}; background:{p['bad_bg']}; border:1px solid {p['bad']}; }}
.chip.na {{ color:{p['na']}; background:{p['na_bg']}; border:1px solid {p['na']}; }}

/* Verdict banners */
.verdict {{ border-radius:14px; padding:16px 18px; margin:6px 0; }}
.verdict h3 {{ margin:0 0 2px; font-size:1.15rem; }}
.verdict.ok {{ background:{p['ok_bg']}; border:1px solid {p['ok']}; }}
.verdict.warn {{ background:{p['warn_bg']}; border:1px solid {p['warn']}; }}
.verdict.bad {{ background:{p['bad_bg']}; border:1px solid {p['bad']}; }}
.flag {{ display:flex; gap:9px; padding:6px 0; border-top:1px solid {p['border']}; font-size:.92rem; }}

/* Verification rows + checklist */
.vrow {{ padding:8px 0; border-top:1px solid {p['border']}; }}
.vrow .fname {{ font-weight:600; }}
.vrow .val {{ color:{p['muted']}; }}
.vrow .reason, .vrow .ev {{ color:{p['muted']}; font-size:.82rem; }}
.vrow .ev {{ font-style:italic; }}

/* File info pill */
.fileinfo {{ display:flex; align-items:center; gap:12px; }}
.fileinfo .meta {{ color:{p['muted']}; font-size:.85rem; }}

/* Table status badges */
.badge {{ padding:2px 10px; border-radius:999px; font-size:.72rem; font-weight:700; }}
</style>
"""
