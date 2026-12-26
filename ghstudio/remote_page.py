"""The page phones and tablets open to watch and control GH Studio (served by remote.py).

It's one self-contained page with no outside files, so it works on a Wi-Fi with no internet.
Add #demo to the address to see it with sample data (used for screenshots).
"""

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0f1114">
<meta name="robots" content="noindex">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<title>GH Studio</title>
<style>
:root { --bg:#0f1114; --bar:#0f1114; --s1:#16181c; --s2:#1d2025; --inset:#0a0b0d; --b:#23262c; --b2:#2d3138;
  --t:#eceef1; --t2:#c5c9d0; --m:#8c929c; --f:#6b717b; --acc:#3d7bf0; --acc2:#5b92f5; --good:#4cb06a;
  --warn:#d4a24a; --bad:#d9534f; --rec:#e5534b; --mono:"Cascadia Mono", Consolas, "SF Mono", Menlo, monospace;
  --ease:cubic-bezier(.2,.7,.2,1); }
* { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
html, body { margin:0; background:var(--bg); color:var(--t2); font:14px/1.4 "Segoe UI", -apple-system, Inter, Roboto,
  "Helvetica Neue", Arial, sans-serif; -webkit-text-size-adjust:100%; }
body { padding-bottom:env(safe-area-inset-bottom); overscroll-behavior-y:none; }
button { font:inherit; color:inherit; cursor:pointer; transition:background-color .15s var(--ease), border-color .15s var(--ease), color .15s var(--ease), transform .1s var(--ease); }
button:active:not(:disabled) { transform:scale(.97); }
button:focus-visible, input:focus-visible { outline:2px solid var(--acc2); outline-offset:2px; }
button:disabled { opacity:.45; cursor:default; }
.hidden { display:none !important; }
.logo { width:28px; height:28px; border-radius:8px; background:var(--s2); border:1px solid var(--b2);
  display:grid; place-items:center; flex:none; }
.logo svg { width:16px; height:16px; }
.cap { font-size:12px; font-weight:500; color:var(--m); }

/* ---------- PIN */
#login { min-height:100vh; display:flex; flex-direction:column; align-items:center; justify-content:center;
  padding:32px 24px; gap:16px; text-align:center; background:var(--bg); }
.lbrand { display:flex; align-items:center; gap:12px; font-size:16px; font-weight:500; color:var(--t); }
#login h1 { font-size:24px; margin:16px 0 0; color:var(--t); font-weight:500; }
#login p { color:var(--m); margin:0; max-width:288px; }
.pinbox { display:flex; gap:8px; margin-top:8px; }
.pinbox span { width:44px; height:52px; border-radius:8px; background:var(--inset); border:1px solid var(--b2);
  display:grid; place-items:center; font:500 22px var(--mono); color:var(--t); }
.pinbox span.on { border-color:var(--acc2); }
.keys { display:grid; grid-template-columns:repeat(3, 80px); gap:8px; margin-top:8px; }
.keys button { height:56px; border-radius:12px; background:var(--s1); border:1px solid var(--b);
  font-size:22px; font-weight:400; color:var(--t); }
.keys button:active { background:var(--s2); }
#err { color:#f08a85; min-height:20px; font-size:13px; }

/* ---------- top */
header { position:sticky; top:0; z-index:5; background:var(--bar); border-bottom:1px solid var(--b);
  padding:calc(8px + env(safe-area-inset-top)) 12px 12px; }
.top { display:flex; align-items:center; gap:8px; }
.title { font-weight:500; color:var(--t); font-size:15px; }
.session { flex:1; min-width:0; color:var(--f); font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.pill { display:flex; align-items:center; gap:8px; height:28px; padding:0 12px; border-radius:14px; font-size:12px;
  font-weight:500; border:1px solid var(--b2); background:transparent; color:var(--m); white-space:nowrap; }
.pill i { width:8px; height:8px; border-radius:4px; background:var(--f); }
.pill.ok { color:var(--t2); } .pill.ok i { background:var(--good); }
.pill.warn { color:var(--t2); } .pill.warn i { background:var(--warn); }
.deck { display:flex; gap:8px; margin-top:12px; align-items:stretch; }
.well { flex:1; min-width:0; background:var(--inset); border:1px solid var(--b); border-radius:12px; padding:8px 12px; overflow:hidden; }
.well .row { display:flex; justify-content:space-between; align-items:center; gap:8px; }
.clock { font:400 clamp(20px, 6.4vw, 28px)/1.2 var(--mono); color:var(--t); font-variant-numeric:tabular-nums; white-space:nowrap; }
#rectime { font-size:13px; color:var(--rec); }
.state { font-size:11px; font-weight:500; color:var(--m); }
.state.rec { color:var(--rec); } .state.play { color:var(--acc2); }
.sub { color:var(--f); font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.transport { display:grid; grid-template-columns:repeat(4, 44px); gap:8px; }
.tb { height:100%; min-height:44px; border-radius:12px; background:var(--s1); border:1px solid var(--b2);
  display:grid; place-items:center; }
.tb:active { background:var(--s2); }
.tb svg { width:20px; height:20px; fill:var(--t2); }
.tb.on { background:var(--acc); border-color:var(--acc); } .tb.on svg { fill:#fff; }
#b-rec svg { width:24px; height:24px; }
#b-rec .dot { fill:var(--rec); }
#b-rec .ring { fill:none; stroke:#555b66; stroke-width:1.5; }
#b-rec.on { background:#2a1716; border-color:var(--rec); }
#b-rec.on .ring { stroke:var(--rec); }
.tray { display:flex; gap:4px; padding:4px; background:var(--inset); border:1px solid var(--b); border-radius:12px; margin-top:12px; }
.tray button { flex:1; height:32px; border:0; border-radius:8px; background:transparent; color:var(--m); font-weight:500; }
.tray button.on { background:var(--s2); color:var(--t); box-shadow:inset 0 0 0 1px var(--b2); }

main { padding:16px 12px 24px; }
.sec { display:flex; align-items:center; justify-content:space-between; margin:8px 4px; min-height:28px; }
.sec .link { background:none; border:0; color:var(--acc2); font-size:13px; font-weight:500; padding:4px; }
.note { color:var(--f); font-size:12px; margin:0 4px 12px; }
.note.warn { color:var(--warn); }

/* outputs picker (sends to) */
.mixes { display:grid; grid-template-columns:repeat(auto-fill, minmax(104px, 1fr)); gap:8px; margin:0 0 16px; }
.mx { display:flex; align-items:center; gap:8px; height:40px; padding:0 12px; min-width:0; border-radius:8px;
  background:var(--s1); border:1px solid var(--b); color:var(--t2); font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.mx i { flex:none; width:8px; height:8px; border-radius:4px; background:var(--c); }
.mx small { color:var(--f); font-weight:400; font-size:11px; }
.mx.on { background:var(--s2); border-color:var(--acc2); color:var(--t); } .mx.on small { color:var(--m); }

/* quick mute */
.qm { display:grid; grid-template-columns:repeat(3, 1fr); gap:8px; margin-bottom:16px; }
.qb { height:56px; border-radius:12px; background:var(--s1); border:1px solid var(--b);
  display:flex; flex-direction:column; align-items:center; justify-content:center; gap:4px; padding:0 4px; min-width:0; }
.qb b { font-size:13px; font-weight:500; color:var(--t); max-width:100%; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.qb small { font-size:11px; color:var(--f); }
.qb.on { background:var(--bad); border-color:var(--bad); } .qb.on b, .qb.on small { color:#fff; }
.qb.empty b { color:var(--f); font-weight:400; }

/* strips */
.strip { background:var(--s1); border:1px solid var(--b); border-radius:12px; margin-bottom:8px; overflow:hidden; }
.strip.muted { border-color:#4a2624; }
.sh { display:flex; align-items:center; gap:8px; height:36px; padding:0 8px 0 12px;
  border-bottom:1px solid var(--b); position:relative; }
.sh::before { content:""; position:absolute; left:0; top:8px; bottom:8px; width:3px; border-radius:0 2px 2px 0; background:var(--c); }
.badge { min-width:20px; height:20px; padding:0 4px; border-radius:4px; background:var(--s2); border:1px solid var(--b2); color:var(--t2);
  font-size:11px; font-weight:500; display:grid; place-items:center; white-space:nowrap; font-variant-numeric:tabular-nums; }
.sh .nm { flex:1; min-width:0; font-weight:500; color:var(--t); font-size:14px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.sh .nm small { color:var(--m); font-weight:400; font-size:11px; margin-left:8px; }
.ro { min-width:68px; text-align:right; font:12px var(--mono); font-variant-numeric:tabular-nums; color:var(--t2); background:var(--inset);
  border:1px solid var(--b); border-radius:4px; padding:4px 8px; }
.sb { display:flex; align-items:center; gap:12px; padding:4px 8px 8px 12px; }
.fz { flex:1; min-width:0; }
.mute { flex:none; width:68px; height:40px; border-radius:8px; background:var(--s2); border:1px solid var(--b2);
  font-size:12px; font-weight:500; color:var(--t2); }
.mute.on { background:var(--bad); border-color:var(--bad); color:#fff; }
.mute.none { visibility:hidden; }
.strip.muted .nm { color:var(--m); }
.meter { height:4px; border-radius:2px; background:var(--inset); overflow:hidden; margin:0 4px; }
.meter i { display:block; height:100%; width:0; background:linear-gradient(90deg, #3d9a58 0 70%, #d4a24a 84%, #d9534f 97%);
  background-size:var(--w, 300px) 100%; transition:width .1s linear; }
.strip.master .badge { font-size:10px; }
.grid { }

input[type=range] { -webkit-appearance:none; appearance:none; display:block; width:100%; height:36px; margin:0;
  background:transparent; touch-action:none; }
input[type=range]:focus { outline:none; }
input[type=range]::-webkit-slider-runnable-track { height:4px; border-radius:2px; border:0;
  background:linear-gradient(90deg, var(--c) var(--p, 75%), var(--b2) var(--p, 75%)); }
input[type=range]::-moz-range-track { height:4px; border-radius:2px; background:var(--b2); border:0; }
input[type=range]::-moz-range-progress { height:4px; border-radius:2px; background:var(--c); }
input[type=range]::-webkit-slider-thumb { -webkit-appearance:none; width:20px; height:32px; margin-top:-14px;
  border-radius:6px; border:1px solid #0a0b0d; background:#dfe2e6; box-shadow:0 1px 3px rgba(0,0,0,.5); }
input[type=range]::-moz-range-thumb { width:18px; height:30px; border-radius:6px; border:1px solid #0a0b0d; background:#dfe2e6; }
input[type=range]:disabled { opacity:.5; }

/* tracks */
.tr { display:flex; align-items:center; gap:12px; background:var(--s1); border:1px solid var(--b);
  border-left:3px solid var(--c); border-radius:12px; padding:8px 12px; margin-bottom:8px; min-height:44px; }
.tr .nm { width:40%; font-weight:500; color:var(--t); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tr .meter { flex:1; height:8px; border-radius:4px; }
.rbtn { width:24px; height:24px; border-radius:12px; display:grid; place-items:center; font-size:11px; font-weight:500;
  background:var(--s2); border:1px solid var(--b2); color:var(--f); flex:none; }
.rbtn.on { background:var(--rec); border-color:var(--rec); color:#fff; }

footer { display:flex; justify-content:space-between; align-items:center; color:var(--f); font-size:12px;
  padding:4px 16px 24px; }
footer button { background:var(--s1); border:1px solid var(--b2); color:var(--t2); border-radius:8px; padding:8px 16px; }

/* sheets */
.shade { position:fixed; inset:0; background:rgba(0,0,0,.6); z-index:20; display:flex; align-items:flex-end; justify-content:center; }
.sheet { width:100%; max-width:520px; background:var(--s1); border:1px solid var(--b2); border-bottom:0;
  border-radius:16px 16px 0 0; padding:20px 16px calc(20px + env(safe-area-inset-bottom)); max-height:88vh; overflow:auto; }
.sheet h2 { margin:0 0 4px; font-size:18px; font-weight:500; color:var(--t); }
.sheet p { margin:0 0 12px; color:var(--m); font-size:13px; }
.sheet input[type=text] { width:100%; height:40px; border-radius:8px; background:var(--inset); border:1px solid var(--b2);
  color:var(--t); font:inherit; font-size:15px; padding:0 12px; }
.sheet input[type=text]:focus { outline:none; border-color:var(--acc2); }
.seg { display:flex; gap:4px; padding:4px; background:var(--inset); border:1px solid var(--b); border-radius:12px; margin-bottom:12px; }
.seg button { flex:1; height:32px; border:0; border-radius:8px; background:transparent; color:var(--m); font-weight:500; }
.seg button.on { background:var(--s2); color:var(--t); box-shadow:inset 0 0 0 1px var(--b2); }
.chips { display:grid; grid-template-columns:repeat(2, 1fr); gap:8px; margin:12px 0 16px; }
.chip { display:flex; align-items:center; gap:8px; height:40px; padding:0 8px; border-radius:8px; background:var(--s1);
  border:1px solid var(--b); text-align:left; color:var(--t2); min-width:0; }
.chip .badge { flex:none; }
.chip span.n { flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-weight:500; }
.chip.on { border-color:var(--acc2); background:var(--s2); color:var(--t); }
.chip .tick { width:20px; height:20px; border-radius:4px; border:1px solid var(--b2); display:grid; place-items:center; font-size:12px; color:transparent; flex:none; }
.chip.on .tick { background:var(--acc); border-color:var(--acc); color:#fff; }
.namerow { display:flex; align-items:center; gap:12px; margin-bottom:8px; }
.namerow label { width:76px; flex:none; display:flex; align-items:center; gap:8px; font-weight:500; color:var(--t2); }
.namerow label i { width:8px; height:8px; border-radius:4px; background:var(--c); }
.btns { display:flex; gap:8px; margin-top:8px; }
.btns button { flex:1; height:44px; border-radius:12px; border:1px solid var(--b2); background:var(--s2); font-weight:500; color:var(--t); }
.btns .primary { background:var(--acc); border-color:var(--acc); color:#fff; }
.btns .danger { background:var(--bad); border-color:var(--bad); color:#fff; }
#toast { position:fixed; left:50%; bottom:calc(24px + env(safe-area-inset-bottom)); transform:translateX(-50%);
  background:var(--s2); border:1px solid var(--b2); color:var(--t); padding:12px 16px; border-radius:12px; font-size:14px;
  max-width:92vw; opacity:0; transition:opacity .2s var(--ease); pointer-events:none; z-index:30; }
#toast.on { opacity:1; }
@media (max-width:480px) { .mx small { display:none; } }
@media (max-width:370px) { .transport { grid-template-columns:repeat(4, 40px); gap:4px; } }
@media (min-width:720px) {
  .transport { grid-template-columns:repeat(4, 64px); gap:8px; }
  header > *, main, footer { max-width:1000px; margin-left:auto; margin-right:auto; }
  .grid { display:grid; grid-template-columns:1fr 1fr; column-gap:8px; }
  .qm { max-width:600px; }
}
.vf, #pager { display:none; }
.strip .meter i { width:var(--lv, 0); }
/* ---------- iPad and larger, held sideways: a desk with upright faders, everything on one screen */
@media (min-width:1000px) and (min-height:600px) {
  #app:not(.hidden) { display:flex; flex-direction:column; height:100vh; height:calc(100dvh - env(safe-area-inset-bottom)); }
  header { position:static; display:flex; flex-wrap:wrap; column-gap:8px; row-gap:8px; padding:calc(4px + env(safe-area-inset-top)) 8px 8px; }
  header > *, main, footer { max-width:none; margin-left:0; margin-right:0; }
  .top { width:100%; }
  .deck { flex:1; margin-top:0; } .transport { grid-template-columns:repeat(4, 72px); }
  .tray { width:360px; margin-top:0; } .tray button { height:auto; font-size:16px; }
  main { flex:1; min-height:0; display:flex; flex-direction:column; padding:8px 8px 0; }
  #mix-note:not(.warn) { display:none; }
  #inputs, #outputs, #tracks { flex:1; min-height:0; }
  #inputs { display:grid; grid-template-columns:300px minmax(0,1fr) 76px 76px; grid-template-rows:auto minmax(0,1fr) 56px; gap:8px 6px; }
  #mixes { grid-area:1 / 1 / 2 / -1; display:grid; grid-auto-flow:column; grid-auto-columns:minmax(0,1fr); grid-template-columns:none; gap:4px; margin:0; }
  .mx { height:48px; padding:0 4px; gap:4px; flex-direction:column; justify-content:center; font-size:13px; }
  .mx i { display:none; } .mx small { line-height:1; }
  #ins-a, #ins-b { grid-area:2 / 1 / 3 / 4; }
  #inputs.p2 #ins-a, #inputs:not(.p2) #ins-b { display:none; }
  #sel-master { grid-area:2 / 4; display:flex; min-height:0; }
  #pager { display:flex; grid-area:3 / 1; gap:4px; padding:4px; background:var(--inset); border:1px solid var(--b); border-radius:12px; }
  #pager button { flex:1; border:0; border-radius:8px; background:transparent; color:var(--m); font-weight:500; }
  #pager button.on { background:var(--s2); color:var(--t); box-shadow:inset 0 0 0 1px var(--b2); }
  .qm { grid-area:3 / 2; max-width:none; margin:0; }
  #inputs .sec { margin:0; } #inputs .sec .cap, #sec-in, #sec-ret { display:none; }
  #sec-out { grid-area:3 / 3; } #sec-qm { grid-area:3 / 4; }
  #inputs .sec .link { width:100%; height:56px; border-radius:12px; background:var(--s1); border:1px solid var(--b); }
  #outputs:not(.hidden), #tracks:not(.hidden) { display:flex; flex-direction:column; }
  #tracks:not(.hidden) { display:grid; grid-template-columns:1fr 1fr; align-content:start; column-gap:8px; overflow:auto; }
  #tracks .note { grid-column:1 / -1; }
  .grid { display:flex; gap:3px; min-width:0; min-height:0; } #outs { flex:1; }
  .strip { display:flex; flex-direction:column; flex:1 1 0; min-width:0; max-width:96px; min-height:0; margin:0;
    border-radius:8px; border-top:3px solid var(--c); }
  #sel-master .strip { max-width:none; background:var(--s2); }
  .sh { flex-direction:column; justify-content:flex-start; gap:2px; height:auto; padding:4px 2px; border:0; }
  .sh::before { display:none; }
  .badge { background:none; border:0; height:14px; color:var(--m); }
  .sh .nm { flex:none; width:100%; height:30px; overflow:hidden; text-align:center; font-size:12px; line-height:15px;
    white-space:normal; overflow-wrap:anywhere; }
  .sh .nm small { display:block; margin:0; }
  .ro { min-width:0; width:100%; text-align:center; font-size:12px; padding:3px 0; } .ro .u { display:none; }
  .sb { flex:1; min-height:0; flex-direction:column; gap:6px; padding:0 2px 4px; }
  .fz { flex:1; min-height:0; width:100%; position:relative; display:flex; justify-content:center; gap:4px; padding:4px 0;
    touch-action:none; -webkit-user-select:none; user-select:none; }
  .fz input[type=range] { position:absolute; opacity:0; pointer-events:none; width:1px; height:1px; }
  .fz:focus-within { outline:2px solid var(--acc2); border-radius:8px; }
  .vf { display:block; order:2; position:relative; width:40px; }
  .vf::before, .vf s { content:""; position:absolute; left:17px; width:6px; border-radius:3px; }
  .vf::before { top:0; bottom:0; background:var(--b2); }
  .vf s { bottom:0; height:var(--p, 75%); background:var(--c); }
  .vf em { position:absolute; left:0; width:40px; height:44px; bottom:calc((100% - 44px) * var(--n, .75)); border-radius:8px;
    border:1px solid #0a0b0d; box-shadow:0 1px 3px rgba(0,0,0,.5); background:linear-gradient(#dfe2e6 46%, #333 46% 54%, #dfe2e6 54%); }
  .strip .meter { order:1; width:6px; height:auto; margin:0; display:flex; align-items:flex-end; border-radius:3px; }
  .strip .meter i { width:100%; height:var(--lv, 0); transition:height .1s linear;
    background:linear-gradient(0deg, #3d9a58 0 70%, #d4a24a 84%, #d9534f 97%) bottom / 100% var(--h, 300px) no-repeat; }
  .mute { width:100%; height:52px; font-size:11px; padding:0; }
  footer { padding:2px 8px 4px; } footer button { padding:4px 16px; }
}
@media (prefers-reduced-motion:reduce) { * { transition:none !important; } }
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute"><defs>
  <symbol id="lg" viewBox="0 0 16 16"><rect x="2" y="7" width="3" height="7" rx="1" fill="#6fa97c"/>
  <rect x="6.5" y="2" width="3" height="12" rx="1" fill="#6e9fd6"/><rect x="11" y="5" width="3" height="9" rx="1" fill="#e5534b"/></symbol>
</defs></svg>

<section id="login">
  <div class="lbrand"><span class="logo"><svg><use href="#lg"/></svg></span>GH Studio</div>
  <h1>Enter the PIN</h1>
  <p>Find it on the laptop in Setup, under Phones and tablets.</p>
  <div class="pinbox" id="pin"><span></span><span></span><span></span><span></span><span></span><span></span></div>
  <div id="err"></div>
  <div class="keys" id="keys"></div>
</section>

<section id="app" class="hidden">
  <header>
    <div class="top">
      <span class="logo"><svg><use href="#lg"/></svg></span>
      <span class="title">GH Studio</span>
      <span class="session" id="session"></span>
      <span class="pill" id="cqpill"><i></i><span>CQ-18T</span></span>
    </div>
    <div class="deck">
    <div class="well">
      <div class="row"><span class="cap">Time</span><span class="state" id="state">STOPPED</span></div>
      <div class="row"><span class="clock" id="clock">00:00.000</span><span class="clock" id="rectime"></span></div>
      <div class="sub" id="info"></div>
    </div>
    <div class="transport">
      <button class="tb" id="b-start" aria-label="Back to the start"><svg viewBox="0 0 24 24"><rect x="5" y="6" width="2.4" height="12" rx=".6"/><path d="M19 6v12L8.6 12z"/></svg></button>
      <button class="tb" id="b-play" aria-label="Play or pause"><svg viewBox="0 0 24 24" id="play-ic"><path d="M8 5.5l11 6.5-11 6.5z"/></svg></button>
      <button class="tb" id="b-stop" aria-label="Stop"><svg viewBox="0 0 24 24"><rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/></svg></button>
      <button class="tb" id="b-rec" aria-label="Record"><svg viewBox="0 0 24 24"><circle class="ring" cx="12" cy="12" r="9.5"/><circle class="dot" cx="12" cy="12" r="6"/></svg></button>
    </div>
    </div>
    <div class="tray"><button id="t-inputs" class="on">Inputs</button><button id="t-outputs">Outputs</button><button id="t-tracks">Tracks</button></div>
  </header>
  <main>
    <div class="note" id="mix-note"></div>
    <div id="inputs">
      <div class="sec" id="sec-out"><span class="cap">Sends to</span><button class="link" id="name-outs">Names</button></div>
      <div class="mixes" id="mixes"></div>
      <div class="sec" id="sec-qm"><span class="cap">Quick mute</span><button class="link" id="edit-qm">Edit</button></div>
      <div class="qm" id="qm"></div>
      <div id="sel-master"></div>
      <div class="sec" id="sec-in"><span class="cap">Inputs 1–16</span></div>
      <div class="grid" id="ins-a"></div>
      <div class="sec" id="sec-ret"><span class="cap">ST · USB · BT · FX returns</span></div>
      <div class="grid" id="ins-b"></div>
      <div id="pager"><button id="pg1" class="on">Inputs 1–16</button><button id="pg2">ST · USB · BT · FX</button></div>
    </div>
    <div id="outputs" class="hidden">
      <div class="sec"><span class="cap">Output faders</span><button class="link" id="name-outs2">Names</button></div>
      <div class="grid" id="outs"></div>
    </div>
    <div id="tracks" class="hidden"></div>
  </main>
  <footer><span id="who">Connected</span><button id="lock">Lock</button></footer>
</section>
<div id="toast"></div>

<script>
"use strict";
const DEMO = location.hash.startsWith("#demo");
const LAW = [[0,null],[40,-60],[150,-40],[300,-25],[450,-15],[600,-7],[750,0],[870,5],[1000,10]];
function posToDb(p){ if(p<=0) return null; for(let i=0;i<LAW.length-1;i++){ const [p0,d0]=LAW[i],[p1,d1]=LAW[i+1];
  if(p<=p1){ const a=d0===null?-89:d0; return a+(d1-a)*(p-p0)/(p1-p0);} } return 10; }
function dbToPos(d){ if(d===null||d===undefined||d===false||d<=-89) return 0; for(let i=0;i<LAW.length-1;i++){ const [p0,d0]=LAW[i],[p1,d1]=LAW[i+1];
  const a=d0===null?-89:d0; if(d<=d1) return Math.round(p0+(p1-p0)*(d-a)/(d1-a)); } return 1000; }
function fmtDb(d){ if(d===null||d===undefined) return "Off"; const r=Math.round(d*10)/10; return (r>0?"+":"")+r.toFixed(1)+" dB"; }
function meterW(v){ if(v===null||v===undefined||v<=0) return 0; const db=20*Math.log10(v); return Math.max(0,Math.min(100,(db+60)/60*100)); }
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let token = DEMO ? "demo" : (localStorage.getItem("ghs-token") || "");
let pin = "", S = null, busy = false, mix = localStorage.getItem("ghs-mix") || "Main LR";
const dragging = {}, lastSend = {};

function toast(t){ const e=$("toast"); e.textContent=t; e.classList.add("on"); clearTimeout(e._t); e._t=setTimeout(()=>e.classList.remove("on"),3000); }

// ---------------------------------------------------------------- PIN
["1","2","3","4","5","6","7","8","9","","0","del"].forEach(k => { const b=document.createElement("button");
  b.innerHTML = k==="del" ? '<svg viewBox="0 0 24 24" width="24" height="24"><path fill="none" stroke="#c9d1d9" stroke-width="1.8" d="M9 6h11v12H9l-6-6z M12.5 9.5l5 5 M17.5 9.5l-5 5"/></svg>' : k;
  if(!k) b.style.visibility="hidden"; b.setAttribute("aria-label", k==="del"?"Delete":k); b.onclick=()=>press(k); $("keys").appendChild(b); });
document.addEventListener("keydown", e => { if(!$("login").classList.contains("hidden")){
  if(/^[0-9]$/.test(e.key)) press(e.key); else if(e.key==="Backspace") press("del"); }});
function drawPin(){ [...$("pin").children].forEach((s,i)=>{ s.textContent=i<pin.length?"•":""; s.classList.toggle("on",i===pin.length); }); }
function press(k){ if(busy) return; if(k==="del") pin=pin.slice(0,-1); else if(pin.length<6) pin+=k; drawPin(); if(pin.length===6) login(); }
async function login(){
  busy = true; $("err").textContent = "";
  try {
    const r = await fetch("api/login", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({pin})});
    const j = await r.json().catch(()=>({}));
    if(r.ok && j.token){ token=j.token; localStorage.setItem("ghs-token", token); showApp(); }
    else $("err").textContent = j.error || "That PIN didn't work.";
  } catch(e){ $("err").textContent = "Can't reach GH Studio. Is this phone on the same Wi-Fi as the laptop?"; }
  pin = ""; drawPin(); busy = false;
}
function showLogin(msg){ $("app").classList.add("hidden"); $("login").classList.remove("hidden"); $("err").textContent=msg||""; drawPin(); }
function showApp(){ $("login").classList.add("hidden"); $("app").classList.remove("hidden"); poll(); }

// ---------------------------------------------------------------- talking to GH Studio
async function api(path, body){
  if(DEMO) return body ? demoCmd(body) : demoState();
  const r = await fetch("api/"+path, {method: body?"POST":"GET", cache:"no-store",
    headers: Object.assign({"X-GH-Token":token}, body?{"Content-Type":"application/json"}:{}), body: body?JSON.stringify(body):undefined});
  if(r.status===401){ localStorage.removeItem("ghs-token"); token=""; showLogin("Enter the PIN again."); throw new Error("auth"); }
  return r.json();
}
async function cmd(body){
  try { const j = await api("cmd", body); if(j && j.message) toast(j.message); return j; }
  catch(e){ if(e.message!=="auth") toast("Can't reach GH Studio."); return {ok:false}; }
}
let pollT = null, fails = 0, polling = false;
async function poll(){
  clearTimeout(pollT);
  if(!token) return;
  if(polling){ pollT = setTimeout(poll, 100); return; }
  polling = true;
  try { S = await api("state"); fails = 0; render(); $("who").textContent = "Connected to " + (S.host || "GH Studio"); }
  catch(e){ if(e.message==="auth"){ polling=false; return; } if(++fails>3) $("who").textContent = "Can't reach GH Studio…"; }
  polling = false;
  pollT = setTimeout(poll, document.hidden ? 2000 : 100);
}
document.addEventListener("visibilitychange", ()=>{ if(!document.hidden && token) poll(); });

// ---------------------------------------------------------------- drawing
function render(){
  const s = S; if(!s) return;
  $("session").textContent = s.session || "";
  const m = s.mixer, pill = $("cqpill");
  pill.className = "pill " + (m.connected ? "ok" : "warn");
  pill.lastChild.textContent = m.connected ? "CQ-18T" : "Mixer not connected";
  const st = $("state");
  st.textContent = {recording:"● RECORDING", playing:"PLAYING"}[s.state] || "STOPPED";
  st.className = "state " + ({recording:"rec", playing:"play"}[s.state] || "");
  $("clock").textContent = s.time;
  $("rectime").textContent = s.state==="recording" ? s.rec_time : "";
  $("info").textContent = s.info;
  $("b-rec").classList.toggle("on", s.state==="recording");
  $("b-play").classList.toggle("on", s.state==="playing");
  $("play-ic").innerHTML = s.state==="playing" ? '<rect x="6.5" y="5.5" width="4" height="13" rx="1"/><rect x="13.5" y="5.5" width="4" height="13" rx="1"/>' : '<path d="M8 5.5l11 6.5-11 6.5z"/>';
  $("b-start").disabled = $("b-play").disabled = s.state==="recording";
  const n = $("mix-note");
  n.classList.toggle("warn", !m.connected);
  n.textContent = m.connected ? "Changes here change the live sound straight away." :
    "GH Studio isn't connected to the CQ. Connect it on the laptop in Setup.";
  drawInputs(s); drawOutputs(s); drawTracks(s);
}
function mixName(x){ return x.name || x.key; }
function curMix(){ return S.mixer.mixes.find(x=>x.key===mix) || S.mixer.mixes[0]; }
function drawInputs(s){
  const m = s.mixer;
  if(!m.mixes.some(x=>x.key===mix)) mix = "Main LR";
  const mb = $("mixes");
  if(mb.childElementCount !== m.mixes.length){ mb.innerHTML = "";
    m.mixes.forEach(x => { const b=document.createElement("button"); b.className="mx";
      b.onclick=()=>{ mix=x.key; localStorage.setItem("ghs-mix", mix); render(); }; mb.appendChild(b); }); }
  [...mb.children].forEach((b,i)=>{ const x=m.mixes[i]; b.style.setProperty("--c", x.color);
    const html = `<i></i>${esc(mixName(x))}` + (x.name ? ` <small>${esc(x.key)}</small>` : "");
    if(b._h!==html){ b.innerHTML=html; b._h=html; } b.classList.toggle("on", x.key===mix);
    if(x.key===mix && mb._shown!==mix){ mb._shown=mix; mb.scrollLeft = Math.max(0, b.offsetLeft - mb.clientWidth/2 + b.clientWidth/2); } });
  const qm = $("qm");
  if(qm.childElementCount !== s.buttons.length){ qm.innerHTML="";
    s.buttons.forEach(b => { const el=document.createElement("button"); el.className="qb";
      el.onclick=()=>{ const bb=S.buttons.find(x=>x.n===b.n); if(!bb.inputs.length) return editMutes(b.n); cmd({action:"mutebtn", n:b.n}); };
      qm.appendChild(el); }); }
  s.buttons.forEach((b,i)=>{ const el=qm.children[i];
    const title = b.name || ("Mute "+b.n);
    const sub = !b.inputs.length ? "Tap to set up" : b.on ? "MUTED" : b.inputs.length+" input"+(b.inputs.length>1?"s":"");
    const html = `<b>${esc(title)}</b><small>${sub}</small>`;
    if(el._h!==html){ el.innerHTML=html; el._h=html; }
    el.classList.toggle("on", !!b.on); el.classList.toggle("empty", !b.inputs.length); el.disabled = !m.connected && !!b.inputs.length; });
  const cm = curMix();
  strip($("sel-master"), "sel", {name: mixName(cm), sub: cm.name ? cm.key : "", color: cm.color, mute: cm.mute, has_mute: cm.has_mute, level:null},
        cm.db, "OUT", {ch:"master", mix:cm.key}, true);
  m.inputs.forEach((c,i) => { const lv = cm.levels[i];
    strip(i<16 ? $("ins-a") : $("ins-b"), "in-"+c.key, c, lv, c.badge, {ch:c.key, mix:null}, false, lv===false); });
}
function drawOutputs(s){
  s.mixer.mixes.forEach(x => strip($("outs"), "out-"+x.key, {name: mixName(x), sub: x.name ? x.key : "", color:x.color, mute:x.mute, has_mute:x.has_mute, level:null},
    x.db, x.key.startsWith("FX") ? "FX" : x.key==="Main LR" ? "LR" : x.key.slice(4), {ch:"master", mix:x.key}, true));
}
// one fader strip; target = {ch, mix}; mix null means "the output picked above"
function strip(box, id, c, db, badge, target, master, hide){
  let el = document.getElementById("st-"+id);
  if(!el){
    el = document.createElement("div"); el.id = "st-"+id; el.className = "strip" + (master?" master":"");
    el.innerHTML = `<div class="sh"><span class="badge"></span><span class="nm"></span><span class="ro"></span></div>
      <div class="sb"><div class="fz"><input type="range" min="0" max="1000" step="1" aria-label="Level"><div class="vf"><s></s><em></em></div><div class="meter"><i></i></div></div>
      <button class="mute">MUTE</button></div>`;
    const rng = el.querySelector("input");
    const tgt = () => ({ch: el._t.ch, mix: el._t.mix || mix});
    rng.addEventListener("pointerdown", ()=>dragging[id]=true);
    const end = ()=>{ if(!dragging[id]) return; dragging[id]=false; sendFader(id, tgt(), +rng.value, true); };
    rng.addEventListener("pointerup", end); rng.addEventListener("pointercancel", end); rng.addEventListener("change", end);
    rng.addEventListener("input", ()=>{ look(el, +rng.value); sendFader(id, tgt(), +rng.value, false); });
    upright(el.querySelector(".fz"), rng, id);
    el.querySelector(".mute").onclick = ()=>{ const on = !el.classList.contains("muted");
      el.classList.toggle("muted", on); const b = el.querySelector(".mute"); b.classList.toggle("on", on);
      b.textContent = on ? "MUTED" : "MUTE"; lastSend["m"+id] = Date.now();
      cmd(Object.assign({action:"mute", on}, tgt())); };
    box.appendChild(el);
  }
  el._t = target;
  el.classList.toggle("hidden", !!hide);
  if(hide) return;
  el.style.setProperty("--c", c.color);
  el.querySelector(".badge").textContent = badge;
  const nm = el.querySelector(".nm"), nh = esc(c.name) + (c.sub ? `<small>${esc(c.sub)}</small>` : "");
  if(nm._h !== nh){ nm.innerHTML = nh; nm._h = nh; }
  const rng = el.querySelector("input"), ls = lastSend[id], key = (target.mix||mix);
  if(!dragging[id] && !(ls && Date.now()-ls.t < 600 && ls.mix===key)){ const p=dbToPos(db); rng.value=p; look(el,p); }
  const mb = el.querySelector(".mute"), canMute = c.has_mute !== false;
  mb.classList.toggle("none", !canMute);
  if(canMute && !(lastSend["m"+id] && Date.now()-lastSend["m"+id] < 600)){
    el.classList.toggle("muted", !!c.mute); mb.classList.toggle("on", !!c.mute); mb.textContent = c.mute ? "MUTED" : "MUTE"; }
  const mt = el.querySelector(".meter"); mt.classList.toggle("hidden", c.level===null || c.level===undefined);
  mt.style.setProperty("--lv", meterW(c.level)+"%"); mt.style.setProperty("--w", mt.clientWidth+"px"); mt.style.setProperty("--h", mt.clientHeight+"px");
  const off = !S.mixer.connected; rng.disabled = off; mb.disabled = off;
}
function look(el, pos){ el.style.setProperty("--p", (pos/10)+"%"); el.style.setProperty("--n", pos/1000);
  el.querySelector(".ro").innerHTML = fmtDb(posToDb(pos)).replace(" dB", '<span class="u"> dB</span>'); }
// Upright faders (iPad). The drag moves the level from where it is, so a tap never jumps a live fader.
const wide = matchMedia("(min-width:1000px) and (min-height:600px)");
function upright(fz, rng, id){
  let g = null;
  fz.addEventListener("pointerdown", e => { if(!wide.matches || rng.disabled || g) return;
    g = {p:e.pointerId, y:e.clientY, v:+rng.value, moved:false}; dragging[id] = true; fz.setPointerCapture(e.pointerId); });
  fz.addEventListener("pointermove", e => { if(!g || e.pointerId!==g.p) return;
    const dy = g.y - e.clientY; if(!g.moved && Math.abs(dy) < 4) return; g.moved = true;
    rng.value = Math.round(Math.max(0, Math.min(1000, g.v + dy / Math.max(1, fz.clientHeight-52) * 1000)));
    rng.dispatchEvent(new Event("input")); });
  const up = e => { if(!g || e.pointerId!==g.p) return; const moved = g.moved; g = null;
    if(moved) rng.dispatchEvent(new Event("change")); else dragging[id] = false; };
  fz.addEventListener("pointerup", up); fz.addEventListener("pointercancel", up);
}
function sendFader(id, t, pos, final){
  const now = Date.now(), l = lastSend[id];
  if(!final && l && now-l.t < 40) return;
  lastSend[id] = {t:now, mix:t.mix}; const d = posToDb(pos);
  cmd({action:"fader", ch:t.ch, mix:t.mix, db: d===null ? null : Math.round(d*10)/10});
}
function drawTracks(s){
  const box = $("tracks");
  if(box._n !== s.tracks.length){ box._n = s.tracks.length;
    box.innerHTML = '<div class="note">' + (s.tracks.length ? "Levels of the tracks that are playing or recording. A red R means the track records." : "No session is open on the laptop.") + '</div>';
    s.tracks.forEach((t,i)=>{ const d=document.createElement("div"); d.className="tr"; d.id="tr-"+i;
      d.innerHTML='<span class="rbtn">R</span><span class="nm"></span><div class="meter"><i></i></div>'; box.appendChild(d); }); }
  s.tracks.forEach((t,i)=>{ const d=$("tr-"+i); d.style.setProperty("--c", t.color); d.querySelector(".nm").textContent=t.name;
    d.querySelector(".rbtn").classList.toggle("on", t.armed); const m=d.querySelector(".meter");
    m.firstChild.style.width=meterW(t.level)+"%"; m.style.setProperty("--w", m.clientWidth+"px"); });
}

// ---------------------------------------------------------------- sheets
function sheet(html){ const sh=document.createElement("div"); sh.className="shade";
  sh.innerHTML='<div class="sheet">'+html+'</div>'; sh.onclick=e=>{ if(e.target===sh) sh.remove(); };
  document.body.appendChild(sh); return sh; }
function ask(title, text, yes, danger){ return new Promise(res=>{
  const sh = sheet(`<h2>${esc(title)}</h2><p>${esc(text)}</p><div class="btns"><button data-a="no">Cancel</button>
    <button data-a="yes" class="${danger?"danger":"primary"}">${esc(yes)}</button></div>`);
  sh.querySelectorAll(".btns button").forEach(b=>b.onclick=()=>{ sh.remove(); res(b.dataset.a==="yes"); });
  sh.onclick=e=>{ if(e.target===sh){ sh.remove(); res(false);} }; }); }
function editMutes(start){
  let n = start || 1;
  const sh = sheet(`<h2>Quick mute buttons</h2><p>Pick the inputs a button mutes. One press mutes them all; press it again to unmute them.</p>
    <div class="seg" id="qseg"></div><input type="text" id="qname" maxlength="16" placeholder="Name, for example Band">
    <div class="chips" id="qchips"></div><div class="btns"><button data-a="close">Cancel</button><button class="primary" data-a="save">Save</button></div>`);
  const sel = {}; S.buttons.forEach(b=>sel[b.n] = {name:b.name, inputs:new Set(b.inputs)});
  const seg = sh.querySelector("#qseg");
  S.buttons.forEach(b=>{ const x=document.createElement("button"); x.textContent="Button "+b.n; x.onclick=()=>{ keep(); n=b.n; draw(); }; seg.appendChild(x); });
  const name = sh.querySelector("#qname"), chips = sh.querySelector("#qchips");
  S.mixer.inputs.forEach(c=>{ const x=document.createElement("button"); x.className="chip"; x.style.setProperty("--c", c.color);
    x.innerHTML=`<span class="badge">${esc(c.badge)}</span><span class="n">${esc(c.name)}</span><span class="tick">✓</span>`;
    x.onclick=()=>{ const s=sel[n].inputs; s.has(c.key)?s.delete(c.key):s.add(c.key); draw(); }; chips.appendChild(x); });
  function keep(){ sel[n].name = name.value.trim(); }
  function draw(){ [...seg.children].forEach((x,i)=>x.classList.toggle("on", i+1===n)); name.value = sel[n].name;
    [...chips.children].forEach((x,i)=>x.classList.toggle("on", sel[n].inputs.has(S.mixer.inputs[i].key))); }
  draw();
  sh.querySelector('[data-a="close"]').onclick=()=>sh.remove();
  sh.querySelector('[data-a="save"]').onclick=async ()=>{ keep(); sh.remove();
    for(const b of S.buttons){ const v=sel[b.n], list=S.mixer.inputs.map(c=>c.key).filter(k=>v.inputs.has(k));
      if(v.name!==b.name || list.join()!==b.inputs.join()) await cmd({action:"mutebtn_set", n:b.n, name:v.name, inputs:list}); }
    toast("Saved."); };
}
function nameOutputs(){
  const sh = sheet(`<h2>Output names</h2><p>Name the CQ's outputs the way your team knows them, for example FOH, Monitor or Zoom. Leave one empty to use the CQ's name.</p>
    <div id="onames"></div><div class="btns"><button data-a="close">Cancel</button><button class="primary" data-a="save">Save</button></div>`);
  const box = sh.querySelector("#onames");
  S.mixer.mixes.forEach(x=>{ const r=document.createElement("div"); r.className="namerow"; r.style.setProperty("--c", x.color);
    r.innerHTML=`<label><i></i>${esc(x.key)}</label><input type="text" maxlength="16">`; r.querySelector("input").value=x.name; box.appendChild(r); });
  sh.querySelector('[data-a="close"]').onclick=()=>sh.remove();
  sh.querySelector('[data-a="save"]').onclick=async ()=>{ const ins=[...box.querySelectorAll("input")]; sh.remove();
    for(let i=0;i<ins.length;i++){ const x=S.mixer.mixes[i], v=ins[i].value.trim(); if(v!==x.name) await cmd({action:"output_name", mix:x.key, name:v}); }
    toast("Saved."); };
}

// ---------------------------------------------------------------- buttons
$("b-start").onclick = ()=>cmd({action:"start"});
$("b-play").onclick = ()=>cmd({action:"play"});
const STOP_TEXT = "GH Studio saves what it has recorded so far.";
$("b-stop").onclick = async ()=>{ if(S && S.state==="recording" && !await ask("Stop recording?", STOP_TEXT, "Stop recording", true)) return; cmd({action:"stop"}); };
$("b-rec").onclick = async ()=>{ if(S && S.state==="recording"){ if(await ask("Stop recording?", STOP_TEXT, "Stop recording", true)) cmd({action:"stop"}); }
  else cmd({action:"record"}); };
const TABS = ["inputs","outputs","tracks"];
TABS.forEach(t => $("t-"+t).onclick = ()=>setTab(t));
function setTab(t){ TABS.forEach(x=>{ $("t-"+x).classList.toggle("on", x===t); $(x).classList.toggle("hidden", x!==t); });
  $("mix-note").classList.toggle("hidden", t==="tracks"); window.scrollTo(0,0); }
function setPage(two){ $("inputs").classList.toggle("p2", two); $("pg1").classList.toggle("on", !two); $("pg2").classList.toggle("on", two); }
$("pg1").onclick = ()=>setPage(false); $("pg2").onclick = ()=>setPage(true);
$("edit-qm").onclick = ()=>S && editMutes(1);
$("name-outs").onclick = $("name-outs2").onclick = ()=>S && nameOutputs();
$("lock").onclick = async ()=>{ try{ if(!DEMO) await api("logout", {}); }catch(e){} localStorage.removeItem("ghs-token"); token=""; clearTimeout(pollT); showLogin(); };

// ---------------------------------------------------------------- sample data for previews (#demo)
const DN = ["Pastor mic","Worship lead","BV 1","BV 2","Choir L","Choir R","Acoustic","Elec gtr","Kick","Snare","OH L","OH R","Bass","Keys L","Keys R","Laptop"];
const DC = ["#e5534b","#e5534b","#f47fb3","#f47fb3","#f47fb3","#f47fb3","#e3b341","#e3b341","#f0883e","#f0883e","#f0883e","#f0883e","#b083f0","#6fa97c","#6fa97c","#6cb6ff"];
const EX = [["st1","ST 1","ST 1","#b083f0"],["st2","ST 2","ST 2","#b083f0"],["usb","USB","USB","#b083f0"],["bt","BT","BT","#b083f0"],
  ["fx1","FX 1","FX 1","#6fa97c"],["fx2","FX 2","FX 2","#6fa97c"],["fx3","FX 3","FX 3","#6fa97c"],["fx4","FX 4","FX 4","#6fa97c"]];
const MX = [["Main LR","FOH","#e6edf3"],["Out 1","Monitor","#6cb6ff"],["Out 2","AyuEar","#6cb6ff"],["Out 3","InEar","#39c5bb"],["Out 4","","#39c5bb"],
  ["Out 5","Zoom","#b083f0"],["Out 6","","#b083f0"],["FX 1","","#6fa97c"],["FX 2","","#6fa97c"],["FX 3","","#6fa97c"],["FX 4","","#6fa97c"]];
const IN = DN.map((n,i)=>({key:"ip"+(i+1), badge:String(i+1), name:n, color:DC[i]})).concat(EX.map(([k,b,n,c])=>({key:k, badge:b, name:n, color:c})));
const demo = {state: location.hash.includes("rec")?"recording":"stopped", t:0, mute: {ip16:true},
  btn: [{n:1,name:"Band",inputs:["ip7","ip8","ip9","ip10","ip11","ip12","ip13","ip14","ip15"]},{n:2,name:"Choir",inputs:["ip3","ip4","ip5","ip6"]},{n:3,name:"",inputs:[]}]};
if(location.hash.includes("qm")) demo.btn[1].inputs.forEach(k=>demo.mute[k]=true);
function demoState(){ demo.t += .2;
  const lv = i => Math.pow(10, (-36 + 26*Math.abs(Math.sin(demo.t*0.7+i*1.3)))/20);
  const base = [-7,-9,-11,-13,-15,-3,-5,-7,-9,-11,-13,-15,-3,-5,-7,-9, -6,-6,-10,-20, -8,-12,-30,-30];
  return {session:"Sunday Service 2026-12-20", state:demo.state, time:"12:48.620", rec_time:"12:48", armed:16, host:"Sound desk laptop",
    info: demo.state==="recording" ? "Recording 16 tracks" : "16 tracks armed · ready to record",
    mixer:{connected:true, inputs: IN.map((c,i)=>Object.assign({}, c, {mute:!!demo.mute[c.key], level: i<16 ? (demo.mute[c.key]?0:lv(i)) : null})),
      mixes: MX.map(([k,nm,c],j)=>({key:k, name:nm, color:c, db: j===0?0:j<7?-3:-8, has_mute: j<7, mute:false,
        levels: base.map((b,i)=> k.startsWith("FX") && i>=20 ? false : (j? b-4+((i*j)%5) : b))}))},
    buttons: demo.btn.map(b=>Object.assign({}, b, {on: b.inputs.length>0 && b.inputs.every(k=>demo.mute[k])})),
    tracks: DN.map((n,i)=>({name:n, color:DC[i], armed:true, level:lv(i+2)}))};
}
function demoCmd(b){ if(b.action==="record") demo.state="recording"; if(b.action==="stop") demo.state="stopped";
  if(b.action==="mute" && b.ch!=="master") demo.mute[b.ch]=b.on;
  if(b.action==="mutebtn"){ const x=demo.btn[b.n-1]; const on=x.inputs.every(k=>demo.mute[k]); x.inputs.forEach(k=>demo.mute[k]=!on); }
  return Promise.resolve({ok:true}); }

if(DEMO && location.hash.includes("pin")){ pin="482"; showLogin(); drawPin(); }
else if(token) showApp(); else showLogin();
if(DEMO){ const t = (location.hash.match(/tab=(\w+)/)||[])[1]; if(t) setTimeout(()=>setTab(t), 50);
  const mx = (location.hash.match(/mix=([\w%]+)/)||[])[1]; if(mx) mix = decodeURIComponent(mx); }
</script>
</body>
</html>
"""
