"""The fixed parts of the Flows manual page: family colors, extra CSS, the script, the cover.

The colors are the app's hues (globals.css --fam-*), in plain values for a standalone page. The cover names the node
count through the @@COUNT@@ mark. Long lines are kept: the page must stay byte for byte what the HTML shipped.
"""

# ruff: noqa: E501

from __future__ import annotations

FAMILY_COLORS = {
    "event": "oklch(66% 0.085 345)",
    "logic": "oklch(66% 0.085 315)",
    "session": "oklch(66% 0.085 285)",
    "dcc": "oklch(66% 0.085 255)",
    "operator": "oklch(66% 0.085 225)",
    "flux": "oklch(66% 0.085 195)",
    "data": "oklch(66% 0.085 165)",
    "action": "oklch(66% 0.085 100)",
    "subflow": "#a3a09c",
    "bridge": "#8a8783",
}

EXTRA_CSS = """
/* Flows manual additions (flux_system core/flows_page.py). */
.node { border:1px solid var(--line); border-left:4px solid var(--fam, var(--acc)); border-radius:8px; background:var(--soft); padding:10px 14px 4px; margin:0 0 12px; scroll-margin-top:18px; }
.node-h { display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; margin-bottom:6px; }
.node-h b { font-size:15px; color:#fff; }
.node-h code { font-size:11.5px; }
.node p.ex { border-left:3px solid var(--fam, var(--acc)); background:var(--deep); padding:6px 10px; border-radius:0 6px 6px 0; }
.tile i { font-style:normal; color:var(--mute); font-size:11.5px; }
.tile.fam { border-left-color:var(--fam); flex-direction:column; align-items:flex-start; gap:2px; }
.tile.fam span { color:var(--fam); min-width:0; }
.find { width:100%; padding:7px 10px; margin:4px 0 12px; border:1px solid var(--line); border-radius:6px; background:var(--deep); color:var(--ink); font:inherit; }
.find:focus { outline:none; border-color:var(--acc); }
.hide { display:none !important; }
"""

SCRIPT = """
(function () {
  var links = {};
  document.querySelectorAll(".side a[data-id]").forEach(function (a) { links[a.dataset.id] = a; });
  var obs = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting || !links[e.target.id]) return;
      Object.keys(links).forEach(function (k) { links[k].classList.remove("on"); });
      links[e.target.id].classList.add("on");
    });
  }, { rootMargin: "-10% 0px -80% 0px" });
  document.querySelectorAll("section[id]").forEach(function (sec) { obs.observe(sec); });
  var find = document.getElementById("find");
  if (find) find.addEventListener("input", function () {
    var q = find.value.trim().toLowerCase();
    document.querySelectorAll("[data-find]").forEach(function (el) {
      el.classList.toggle("hide", !!q && el.dataset.find.indexOf(q) < 0);
    });
  });
})();
"""

COVER_TEMPLATE = (
    '<section class="cover">\n'
    '  <div class="logo">FLUX</div>\n'
    '  <div class="sub">Flows : le graph d\'automatisation</div>\n'
    "  <p>Des petites automatisations du pipeline dessinees en nodes, comme un reseau Houdini : copier les dailies, archiver, publier, convertir, prevenir l'equipe. Partie 1 : comprendre et utiliser l'editeur. Partie 2 : ce qui marche aujourd'hui et ce qui arrive. Partie 3 : les @@COUNT@@ nodes, avec un exemple chacun.</p>\n"
    '  <div class="flow"><div class="box a"><b>Button</b>depart</div><span class="arr">→</span><div class="box"><b>FindPublishes</b>publishs du jour</div><span class="arr">→</span><div class="box"><b>ForEach</b>un tour par publish</div><span class="arr">→</span><div class="box"><b>Copy</b>vers les dailies</div><span class="arr">→</span><div class="box"><b>Notify</b>previent l\'equipe</div></div>\n'
    '  <div class="go"><a class="pill-link" href="#global">1. Global</a><a class="pill-link" href="#dispo">2. Dispo et a venir</a><a class="pill-link" href="#nodes">3. Index des nodes</a></div>\n'
    "  <div class=\"meta\">Genere depuis <code>docs/user/flows/</code> · le bouton (i) d'un node dans l'editeur affiche la meme description · Licence MPL-2.0</div>\n"
    "</section>"
)
