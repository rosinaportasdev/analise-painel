import base64, json, os, sys
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

from pathlib import Path
PAINEL = Path(__file__).resolve().parent
SAIDA = sys.argv[1]
ITER = 1_500_000

senha = os.environ["PAINEL_SENHA"].encode()
def abrir_fonte():
    cru = PAINEL / "index.html"
    if cru.exists():
        return cru.read_text(encoding="utf8")
    d = json.loads((PAINEL / "index.html.enc").read_text())
    k = PBKDF2HMAC(hashes.SHA256(), 32, base64.b64decode(d["s"]), d["n"]).derive(senha)
    return AESGCM(k).decrypt(base64.b64decode(d["i"]), base64.b64decode(d["c"]), None).decode("utf8")

if len(sys.argv) > 2 and sys.argv[2] == "--cifrar-fonte":
    _h = (PAINEL / "index.html").read_text(encoding="utf8")
    _s, _i = os.urandom(16), os.urandom(12)
    _k = PBKDF2HMAC(hashes.SHA256(), 32, _s, ITER).derive(senha)
    (PAINEL / "index.html.enc").write_text(json.dumps({"s": base64.b64encode(_s).decode(), "i": base64.b64encode(_i).decode(), "n": ITER, "c": base64.b64encode(AESGCM(_k).encrypt(_i, _h.encode("utf8"), None)).decode()}))
    print("fonte cifrada em index.html.enc"); sys.exit(0)

html = abrir_fonte()

PWA = """<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<link rel="manifest" href="manifest.webmanifest">
<meta name="theme-color" content="#00552b">
<link rel="icon" href="favicon.png">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Análise">
"""
html = PWA + html

dados = (PAINEL / "dados.json").read_text(encoding="utf8")
json.loads(dados)

antigo_snap = 'try { const r = await fetch("dados.json", { cache: "no-store" }); if (r.ok) return await r.json(); } catch (e) { /* sem cópia publicada */ }'
antigo_db = 'const db = window.claude && window.claude.use ? await window.claude.use("db") : null;'
assert antigo_snap in html and antigo_db in html
html = html.replace(antigo_snap, "return JSON.parse(document.getElementById('dados-embutidos').textContent);")
html = html.replace(antigo_db, "const db = null;")
dado_tag = '<script type="application/json" id="dados-embutidos">' + dados.replace("<", "\\u003c") + "</script>\n"
monitor = PAINEL / "monitor.json"
if monitor.exists():
    dado_tag += '<script type="application/json" id="monitor-embutido">' + monitor.read_text(encoding="utf8").replace("<", "\\u003c") + "</script>\n"
assert html.count("<script>") == 1
html = html.replace("<script>", dado_tag + "<script>", 1)

salt, iv = os.urandom(16), os.urandom(12)
chave = PBKDF2HMAC(hashes.SHA256(), 32, salt, ITER).derive(senha)
cifrado = AESGCM(chave).encrypt(iv, html.encode("utf8"), None)
b64 = lambda b: base64.b64encode(b).decode()

pagina = """<meta charset="utf-8">
<title>Análise</title>
%PWA%
<meta name="claude:viewport-fit-sides" content="cover">
<style>
:root { --bg:#f2f4f7; --card:#fff; --ink:#1b2533; --muted:#6b7686; --line:#e2e6ec; --brand:#14365d; --accent:#1a5fb4; --crit:#b3261e; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg:#10151c; --card:#19202a; --ink:#e6eaf0; --muted:#8792a2; --line:#2a3340; --brand:#0d2440; --accent:#6aa9f0; --crit:#ff8278; color-scheme: dark; } }
:root[data-theme="dark"] { --bg:#10151c; --card:#19202a; --ink:#e6eaf0; --muted:#8792a2; --line:#2a3340; --brand:#0d2440; --accent:#6aa9f0; --crit:#ff8278; color-scheme: dark; }
* { box-sizing: border-box; }
body { background: var(--bg); color: var(--ink); font: 15px/1.5 "Segoe UI", Roboto, Arial, sans-serif; min-height: 100vh; display: grid; place-items: center; padding-block: 24px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
main { width: min(380px, 100%); background: var(--card); border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
header { background: var(--brand); color: #fff; padding: 18px 20px; display: flex; align-items: center; }
header img { width: 34px; height: 34px; border-radius: 6px; margin-right: 12px; }
header b { font-size: 1.1rem; font-weight: 700; padding-right: 12px; margin-right: 12px; border-right: 1px solid rgba(255,255,255,.35); }
header span { font-weight: 500; font-size: 1.1rem; }
form { display: grid; gap: 12px; padding: 20px; }
label { font-size: .9rem; color: var(--muted); }
input { font: inherit; padding: 11px 12px; border: 1px solid var(--line); border-radius: 6px; background: var(--bg); color: var(--ink); width: 100%; }
input:focus-visible, button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
button { font: inherit; font-weight: 600; padding: 11px 12px; border: 0; border-radius: 6px; background: var(--accent); color: #fff; cursor: pointer; }
:root[data-theme="dark"] button, :root:not([data-theme="light"]) button { color: #10151c; }
button[disabled] { opacity: .6; cursor: wait; }
#erro { color: var(--crit); font-size: .9rem; min-height: 1.3em; }
</style>
<main id="caixa">
  <header><img src="icon-192.png" alt=""><b>Rosina Portas</b><span>Análise</span></header>
  <form id="f">
    <label for="senha">Senha de acesso</label>
    <input id="senha" type="password" autocomplete="current-password" autofocus required>
    <div id="erro" role="alert"></div>
    <button id="ok" type="submit">Entrar</button>
  </form>
</main>
<script>
(function () {
  "use strict";
  if ("serviceWorker" in navigator) { navigator.serviceWorker.register("sw.js").catch(() => {}); }
  const P = %PAYLOAD%;
  const bin = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const erro = document.getElementById("erro"), ok = document.getElementById("ok"), campo = document.getElementById("senha");
  async function abrir(senha) {
    const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(senha), "PBKDF2", false, ["deriveKey"]);
    const chave = await crypto.subtle.deriveKey({ name: "PBKDF2", salt: bin(P.s), iterations: P.n, hash: "SHA-256" }, base, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
    const claro = await crypto.subtle.decrypt({ name: "AES-GCM", iv: bin(P.i) }, chave, bin(P.c));
    return new TextDecoder().decode(claro);
  }
  function mostrar(html) { document.open(); document.write(html); document.close(); }
  async function tentar(senha, lembrar) {
    try {
      const html = await abrir(senha);
      if (lembrar) { try { localStorage.setItem("analise-acesso", senha); } catch (e) {} }
      mostrar(html);
      return true;
    } catch (e) { return false; }
  }
  document.getElementById("f").addEventListener("submit", async ev => {
    ev.preventDefault();
    if (!(window.crypto && crypto.subtle)) { erro.textContent = "Este navegador não permite abrir o painel. Use Chrome, Safari ou Edge atualizado."; return; }
    const agora = Date.now();
    let est = { n: 0, ate: 0 };
    try { est = JSON.parse(localStorage.getItem("analise-tent") || "") || est; } catch (e) {}
    if (est.ate > agora) { erro.textContent = "Muitas tentativas. Aguarde " + Math.ceil((est.ate - agora) / 1000) + " s."; return; }
    ok.disabled = true; erro.textContent = "Verificando…";
    const certo = await tentar(campo.value, true);
    if (certo) { try { localStorage.removeItem("analise-tent"); } catch (e) {} return; }
    est.n += 1;
    if (est.n >= 5) { est.ate = Date.now() + Math.min(900, 30 * Math.pow(2, est.n - 5)) * 1000; }
    try { localStorage.setItem("analise-tent", JSON.stringify(est)); } catch (e) {}
    ok.disabled = false; erro.textContent = "Senha incorreta." + (est.n >= 5 ? " Aguarde antes de tentar de novo." : " Tentativa " + est.n + " de 5."); campo.select();
  });
  try { const salva = localStorage.getItem("analise-acesso"); if (salva) tentar(salva, false).then(c => { if (!c) { try { localStorage.removeItem("analise-acesso"); } catch (e) {} } }); } catch (e) {}
})();
</script>
""".replace("%PWA%", PWA).replace("%PAYLOAD%", json.dumps({"s": b64(salt), "i": b64(iv), "n": ITER, "c": b64(cifrado)}))

open(SAIDA, "w", encoding="utf8").write(pagina)
print("ok", len(pagina) // 1024, "KB")
