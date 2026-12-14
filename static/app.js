"use strict";
// SophIA: interface. Estados do player: parado, lendo, pausado, gravando, transcrevendo,
// pensando, tutor, aguardando (esperando o roteiro ficar pronto), fim.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const st = {
  cfg: null, art: null, segs: [], idx: 0, estado: "parado", ficha: 0,
  gravador: null, gravandoTipo: "pergunta", fluxo: null, poll: null, notasPoll: null,
  capturando: null,
};
const leitor = new Audio();
const tutor = new Audio();
leitor.preservesPitch = tutor.preservesPitch = true;

// ------------------------------------------------------------------ utilidades
async function api(url, opts = {}) {
  if (opts.json !== undefined) {
    opts.body = JSON.stringify(opts.json);
    opts.headers = { "Content-Type": "application/json" };
    opts.method = opts.method || "POST";
  }
  const r = await fetch(url, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r;
}

let avisoTimer;
function avisar(msg, ms = 3500) {
  const el = $("#aviso");
  el.textContent = msg;
  el.classList.remove("oculto");
  clearTimeout(avisoTimer);
  avisoTimer = setTimeout(() => el.classList.add("oculto"), ms);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// sinais sonoros curtos, úteis quando não se está olhando para a tela
let ctxAudio;
function bip(tipo) {
  if (!st.cfg?.player.sons) return;
  ctxAudio = ctxAudio || new AudioContext();
  const notas = { gravar: [520, 780], enviar: [780, 520], pronto: [660], erro: [220, 180], marcar: [880, 1100] }[tipo];
  let t = ctxAudio.currentTime;
  for (const f of notas) {
    const o = ctxAudio.createOscillator(), g = ctxAudio.createGain();
    o.frequency.value = f; o.type = "sine";
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(0.18, t + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t + 0.13);
    o.connect(g).connect(ctxAudio.destination);
    o.start(t); o.stop(t + 0.14); t += 0.12;
  }
}

// ------------------------------------------------------------------ navegação
function mostrar(tela) {
  $("#tela-biblioteca").classList.toggle("oculto", tela !== "biblioteca");
  $("#tela-player").classList.toggle("oculto", tela !== "player");
}

async function abrirBiblioteca() {
  pararTudo();
  st.art = null;
  clearInterval(st.poll);
  $("#titulo-topo").textContent = "";
  mostrar("biblioteca");
  history.replaceState(null, "", "/");
  await carregarLista();
}

async function carregarLista() {
  const itens = await api("/api/artigos");
  const el = $("#lista-artigos");
  $("#biblioteca-contador").textContent = itens.length || "";
  if (!itens.length) { el.innerHTML = `<p class="sutil">Nenhum artigo ainda.</p>`; return; }
  el.innerHTML = itens.map(m => {
    const estados = { novo: "na fila", preparando: "preparando…", parcial: `preparando ${m.progresso}`,
      pronto: "pronto", erro: "erro" };
    const prog = m.n_segmentos ? Math.round(100 * Math.min(m.posicao, m.n_segmentos) / m.n_segmentos) : 0;
    return `<article class="cartao item-artigo" data-id="${esc(m.id)}">
      <h3>${esc(m.titulo)}</h3>
      <div class="acoes"><span class="etiqueta ${m.estado === "erro" ? "erro" : ""}">${estados[m.estado] || m.estado}</span>
        <span class="sutil pequeno">${prog ? `${prog}% ouvido` : ""}</span></div>
      ${m.erro ? `<p class="sutil pequeno">${esc(m.erro).slice(0, 200)}</p>` : ""}
      <div class="acoes"><span class="sutil pequeno">${esc(m.criado.slice(0, 10))} · modo ${esc(m.modo)}</span>
        <button class="remover" data-remover="${esc(m.id)}">remover</button></div>
    </article>`;
  }).join("");
  if (itens.some(m => ["novo", "preparando", "parcial"].includes(m.estado))) {
    clearTimeout(st.listaTimer);
    st.listaTimer = setTimeout(() => !st.art && carregarLista(), 4000);
  }
}

$("#lista-artigos").addEventListener("click", async e => {
  const rem = e.target.closest("[data-remover]");
  if (rem) {
    e.stopPropagation();
    if (confirm("Remover este artigo e o áudio gerado? As notas no cofre continuam.")) {
      await api(`/api/artigos/${rem.dataset.remover}`, { method: "DELETE" });
      carregarLista();
    }
    return;
  }
  const item = e.target.closest(".item-artigo");
  if (item) abrirArtigo(item.dataset.id);
});

async function importar(form) {
  try {
    avisar("Importando…");
    const m = await api("/api/artigos", { method: "POST", body: form });
    avisar("Preparando o roteiro. Você já pode abrir e começar a ouvir quando a primeira parte ficar pronta.", 6000);
    abrirArtigo(m.id);
  } catch (e) { avisar("Erro: " + e.message, 6000); }
}
$("#arquivo").addEventListener("change", e => {
  const f = e.target.files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("arquivo", f);
  fd.append("modo", $("#modo-import").value);
  importar(fd);
  e.target.value = "";
});
const soltar = $("#soltar");
soltar.addEventListener("dragover", e => { e.preventDefault(); soltar.classList.add("sobre"); });
soltar.addEventListener("dragleave", () => soltar.classList.remove("sobre"));
soltar.addEventListener("drop", e => {
  e.preventDefault(); soltar.classList.remove("sobre");
  const f = e.dataTransfer.files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("arquivo", f);
  fd.append("modo", $("#modo-import").value);
  importar(fd);
});
$("#importar-url").addEventListener("click", () => {
  const url = $("#url").value.trim();
  if (!url) return;
  const fd = new FormData();
  fd.append("url", url);
  fd.append("modo", $("#modo-import").value);
  importar(fd);
  $("#url").value = "";
});
$("#ir-biblioteca").addEventListener("click", abrirBiblioteca);

// ------------------------------------------------------------------ artigo
async function abrirArtigo(id) {
  pararTudo();
  const d = await api(`/api/artigos/${id}`);
  st.art = d.meta;
  st.segs = d.roteiro.segmentos;
  st.roteiro = d.roteiro;
  st.idx = Math.min(d.meta.posicao || 0, Math.max(st.segs.length - 1, 0));
  st.eventos = d.sessao.eventos;
  history.replaceState(null, "", `#${id}`);
  mostrar("player");
  $("#titulo-topo").textContent = d.roteiro.titulo || d.meta.titulo;
  desenharArtigo();
  desenharConversa();
  desenharNotas();
  grafoNovoArtigo();
  setEstado("parado");
  clearInterval(st.poll);
  st.poll = setInterval(atualizarRoteiro, 3000);
}

async function atualizarRoteiro() {
  if (!st.art) return;
  if (["pronto", "erro"].includes(st.art.estado) && st.art.notas?.estado !== "gerando") return;
  const d = await api(`/api/artigos/${st.art.id}`).catch(() => null);
  if (!d) return;
  const novos = d.roteiro.segmentos.length !== st.segs.length;
  st.art = d.meta;
  st.roteiro = d.roteiro;
  if (novos) {
    st.segs = d.roteiro.segmentos;
    desenharArtigo();
    if (st.estado === "aguardando" && st.idx < st.segs.length) tocar(st.idx);
  } else {
    desenharEstadoArtigo();
  }
  desenharNotas();
}

function desenharEstadoArtigo() {
  const m = st.art, el = $("#art-estado");
  let txt = "";
  if (m.estado === "novo" || (m.estado === "preparando" && !st.segs.length))
    txt = "A IA está preparando o roteiro de áudio (lendo o PDF, tirando referências e explicando figuras). A primeira parte leva um ou dois minutos.";
  else if (m.estado === "parcial" || m.estado === "preparando")
    txt = `Preparando o restante do artigo (${m.progresso}). Você já pode ouvir o começo.`;
  else if (m.estado === "erro")
    txt = `Erro ao preparar: ${m.erro}`;
  el.textContent = txt;
  el.classList.toggle("oculto", !txt);
  if (m.estado === "erro" && !$("#tentar-de-novo")) {
    el.insertAdjacentHTML("beforeend", ` <button class="botao fantasma" id="tentar-de-novo">Tentar de novo</button>`);
    $("#tentar-de-novo").onclick = async () => {
      await api(`/api/artigos/${m.id}/preparar`, { json: {} });
      st.art.estado = "preparando"; desenharEstadoArtigo();
    };
  }
  atualizarProgresso();
}

function desenharArtigo() {
  const rt = st.roteiro;
  $("#art-titulo").textContent = rt.titulo || st.art.titulo;
  $("#art-autores").textContent = rt.autores || "";
  $("#glossario").classList.toggle("oculto", !rt.glossario?.length);
  $("#glossario-lista").innerHTML = (rt.glossario || [])
    .map(g => `<dt>${esc(g.termo)}</dt><dd>${esc(g.explicacao)}</dd>`).join("");
  const marcados = new Set((st.eventos || []).filter(e => e.tipo === "marcador").map(e => e.seg));
  const perguntados = new Set((st.eventos || []).filter(e => e.tipo !== "marcador").map(e => e.seg));
  $("#transcricao").innerHTML = st.segs.map((s, i) =>
    `<div class="seg ${s.tipo}" data-i="${i}">${esc(s.texto)}${
      marcados.has(i) || perguntados.has(i) ? `<span class="marcas">${marcados.has(i) ? ic("marcar") : ""}${perguntados.has(i) ? ic("conversa") : ""}</span>` : ""}</div>`
  ).join("");
  destacar(false);
  desenharEstadoArtigo();
}

$("#transcricao").addEventListener("click", e => {
  const s = e.target.closest(".seg");
  if (s) tocar(+s.dataset.i);
});

function destacar(rolar = true) {
  $$(".seg.atual").forEach(el => el.classList.remove("atual"));
  const el = $(`.seg[data-i="${st.idx}"]`);
  if (el) {
    el.classList.add("atual");
    if (rolar) el.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  atualizarProgresso();
}

function atualizarProgresso() {
  const n = st.segs.length;
  $("#barra").style.width = n ? `${(100 * st.idx) / n}%` : "0";
  $("#progresso-texto").textContent = n ? `Trecho ${Math.min(st.idx + 1, n)} de ${n}${st.roteiro?.completo ? "" : " (ainda preparando)"}` : "";
}

let salvarPosTimer;
function salvarPosicao() {
  clearTimeout(salvarPosTimer);
  salvarPosTimer = setTimeout(() => st.art && api(`/api/artigos/${st.art.id}/posicao`, { json: { seg: st.idx } }).catch(() => {}), 800);
}

const ic = n => `<svg class="ic"><use href="#i-${n}"/></svg>`;

// ------------------------------------------------------------------ estado e player
const TEXTO_ESTADO = {
  parado: ["Pronto para começar", ic("mic") + "Perguntar"],
  lendo: ["Lendo", ic("mic") + "Perguntar"],
  pausado: ["Pausado", ic("mic") + "Perguntar"],
  gravando: ["Ouvindo você…", "Enviar pergunta"],
  transcrevendo: ["Entendendo sua fala…", "Aguarde"],
  pensando: ["Pensando…", "Aguarde"],
  tutor: ["Respondendo", "Pular resposta"],
  aguardando: ["Esperando o preparo do próximo trecho…", "Aguarde"],
  fim: ["Fim do artigo", ic("mic") + "Perguntar"],
};

function setEstado(e) {
  st.estado = e;
  const [txt, botao] = TEXTO_ESTADO[e];
  $("#estado").className = "estado " + e;
  document.body.dataset.estado = e;
  $("#estado-texto").textContent = txt;
  const b = $("#botao-principal");
  b.innerHTML = botao;
  b.classList.toggle("gravando", e === "gravando");
  // botão Pausar / Continuar
  const pausa = {
    lendo: ["pause", "Pausar leitura"], tutor: ["stop", "Parar resposta"],
    pausado: ["play", "Continuar"], parado: ["play", "Começar"], fim: ["repetir", "Ouvir de novo"],
  }[e] || ["play", "Aguarde…"];
  $("#pausa-simbolo").innerHTML = ic(pausa[0]);
  $("#pausa-rotulo").textContent = pausa[1];
  $("#botao-pausa").setAttribute("aria-label", pausa[1]);
  $("#botao-pausa").classList.toggle("ativo", ["lendo", "tutor"].includes(e));
  $("#botao-pausa").disabled = !["lendo", "tutor", "pausado", "parado", "fim"].includes(e);
  $("#botao-cancelar").classList.toggle("oculto", !["gravando", "transcrevendo", "pensando", "tutor"].includes(e));
  $("#dica-principal").textContent = {
    lendo: "Pausa a leitura e grava sua pergunta",
    gravando: "Aperte de novo quando terminar de falar",
    transcrevendo: "Cancelar descarta a pergunta",
    pensando: "Cancelar descarta a pergunta",
    tutor: "Ou espere a resposta terminar; Cancelar para a fala",
    pausado: "Faça uma pergunta ou toque em Continuar",
  }[e] || "";
  if ("mediaSession" in navigator)
    navigator.mediaSession.playbackState = ["lendo", "tutor"].includes(e) ? "playing" : "paused";
}

function urlAudio(i) { return `/api/artigos/${st.art.id}/audio/${i}`; }

function tocar(i) {
  if (!st.art) return;
  const ficha = ++st.ficha;
  tutor.pause();
  if (i >= st.segs.length) {
    if (!st.roteiro.completo) { st.idx = i; setEstado("aguardando"); return; }
    setEstado("fim"); bip("pronto"); return;
  }
  st.idx = Math.max(0, i);
  destacar();
  salvarPosicao();
  leitor.src = urlAudio(st.idx);
  leitor.playbackRate = velocidade();
  setEstado("lendo");
  leitor.play().catch(() => { if (ficha === st.ficha) setEstado("pausado"); });
  atualizarMidia();
  for (const k of [1, 2]) if (st.idx + k < st.segs.length) fetch(urlAudio(st.idx + k)).catch(() => {});
}

leitor.addEventListener("ended", () => {
  if (st.estado !== "lendo") return;
  const ficha = st.ficha, prox = st.idx + 1;
  const pausa = st.segs[prox]?.tipo === "secao" ? st.cfg.player.pausa_secoes_ms : st.cfg.player.pausa_trechos_ms;
  setTimeout(() => { if (ficha === st.ficha && st.estado === "lendo") tocar(prox); }, pausa);
});

leitor.addEventListener("error", async () => {
  if (!leitor.src || st.estado !== "lendo") return;
  let msg = "Não consegui gerar o áudio deste trecho.";
  try { await api(leitor.src); } catch (e) { msg = e.message; }
  setEstado("pausado");
  bip("erro");
  avisar(msg, 8000);
});

function continuar() {
  if (!st.segs.length) { avisar("O roteiro ainda está sendo preparado."); return; }
  if (st.estado === "fim") return tocar(0);
  const mesmo = leitor.src && leitor.src.endsWith(`/audio/${st.idx}`) && leitor.currentTime > 0 && !leitor.ended;
  if (mesmo) {
    st.ficha++;
    leitor.currentTime = Math.max(0, leitor.currentTime - 2); // retoma com um pouco de contexto
    leitor.playbackRate = velocidade();
    setEstado("lendo");
    leitor.play();
  } else {
    tocar(st.idx);
  }
}

function pausarLeitura() {
  st.ficha++;
  leitor.pause();
}

function pararTudo() {
  st.ficha++;
  leitor.pause();
  tutor.pause();
  if (st.gravador?.state === "recording") cancelarGravacao();
}

function velocidade() { return +$("#velocidade").value; }
$("#velocidade").addEventListener("input", e => {
  $("#vel-valor").textContent = (+e.target.value).toFixed(2).replace(/0$/, "") + "×";
  leitor.playbackRate = tutor.playbackRate = +e.target.value;
  clearTimeout(st.velTimer);
  st.velTimer = setTimeout(() => api("/api/config", { json: { player: { velocidade: +e.target.value } } }), 800);
});

// ------------------------------------------------------------------ ações
const ACOES = {
  principal: { nome: "Botão principal", dica: "lendo → grava pergunta → envia → pula resposta → continua" },
  perguntar: { nome: "Perguntar", dica: "pausa e grava uma pergunta (aperte de novo para enviar)" },
  ideia: { nome: "Elaborar ideia", dica: "pausa e grava uma ideia sua para o tutor ajudar a refinar" },
  pausar: { nome: "Pausar / continuar", dica: "" },
  cancelar: { nome: "Cancelar", dica: "interrompe a fala do tutor, descarta a gravação ou a pergunta em andamento" },
  voltar: { nome: "Trecho anterior", dica: "" },
  avancar: { nome: "Próximo trecho", dica: "" },
  repetir: { nome: "Repetir trecho", dica: "" },
  marcar: { nome: "Marcar trecho", dica: "guarda o trecho como importante para as notas" },
};

function executar(acao) {
  if (!st.art || $("#tela-player").classList.contains("oculto")) return;
  const e = st.estado;
  switch (acao) {
    case "principal":
      if (e === "lendo") return gravar("pergunta");
      if (e === "gravando") return enviarGravacao();
      if (e === "tutor") { tutor.pause(); fimDaResposta(); return; }
      if (["parado", "pausado", "fim"].includes(e)) return continuar();
      return;
    case "perguntar":
    case "ideia":
      if (e === "gravando") return enviarGravacao();
      if (["transcrevendo", "pensando"].includes(e)) return avisar("Aguarde a resposta anterior.");
      return gravar(acao === "ideia" ? "ideia" : "pergunta");
    case "pausar":
      if (e === "lendo") { pausarLeitura(); setEstado("pausado"); return; }
      if (e === "tutor") { tutor.pause(); fimDaResposta(); return; }
      if (["parado", "pausado", "fim"].includes(e)) return continuar();
      return;
    case "cancelar": return cancelar();
    case "voltar": return tocar(st.idx - 1);
    case "avancar": return tocar(st.idx + 1);
    case "repetir": return tocar(st.idx);
    case "marcar": return marcar();
  }
}

// na tela, o botão grande é sempre "perguntar"; quem continua a leitura é o ▶
$("#botao-principal").addEventListener("click", () => executar(st.estado === "tutor" ? "principal" : "perguntar"));
$$("[data-acao]").forEach(b => b.addEventListener("click", () => executar(b.dataset.acao)));

async function marcar() {
  const ev = await api(`/api/artigos/${st.art.id}/marcar`, { json: { seg: st.idx } });
  st.eventos.push(ev);
  bip("marcar");
  avisar("Trecho marcado como importante");
  desenharConversa();
  desenharArtigo();
}

// ------------------------------------------------------------------ gravação e perguntas
async function gravar(tipo) {
  pausarLeitura();
  tutor.pause();
  st.gravandoTipo = tipo;
  try {
    const mic = st.cfg.player.microfone;
    st.fluxo = await navigator.mediaDevices.getUserMedia({
      audio: { deviceId: mic ? { exact: mic } : undefined, echoCancellation: true, noiseSuppression: true },
    });
  } catch (e) {
    setEstado("pausado");
    bip("erro");
    return avisar("Não consegui usar o microfone: " + e.message, 6000);
  }
  const partes = [];
  st.gravador = new MediaRecorder(st.fluxo, { mimeType: "audio/webm;codecs=opus" });
  st.gravador.ondataavailable = ev => ev.data.size && partes.push(ev.data);
  st.gravador.onstop = () => {
    st.fluxo.getTracks().forEach(t => t.stop());
    if (st.gravador.cancelado) return;
    processarFala(new Blob(partes, { type: "audio/webm" }));
  };
  st.gravador.start();
  setEstado("gravando");
  $("#estado-texto").textContent = tipo === "ideia" ? "Ouvindo sua ideia…" : "Ouvindo sua pergunta…";
  bip("gravar");
}

function enviarGravacao() {
  if (st.gravador?.state === "recording") { bip("enviar"); st.gravador.stop(); }
}

function cancelarGravacao() {
  if (st.gravador?.state === "recording") {
    st.gravador.cancelado = true;
    st.gravador.stop();
    setEstado("pausado");
    avisar("Gravação cancelada");
  }
}

// Cancela o que estiver acontecendo e deixa a leitura pausada no mesmo trecho.
function cancelar() {
  const e = st.estado;
  if (e === "gravando") { cancelarGravacao(); bip("erro"); return; }
  if (e === "transcrevendo" || e === "pensando") {
    if (st.pedido) {
      st.pedido.abort();
      if (st.pedido.id) api(`/api/artigos/${st.art.id}/cancelar`, { json: { id: st.pedido.id } }).catch(() => {});
    }
    st.pedido = null;
    setEstado("pausado"); bip("erro");
    return avisar("Pergunta cancelada");
  }
  if (e === "tutor") {
    tutor.pause();
    setEstado("pausado"); bip("erro"); atualizarMidia();
    return avisar("Resposta interrompida (ela continua na conversa)");
  }
  if (e === "lendo") { pausarLeitura(); setEstado("pausado"); }
}

async function processarFala(blob) {
  setEstado("transcrevendo");
  const pedido = st.pedido = new AbortController();
  const fd = new FormData();
  fd.append("audio", blob, "fala.webm");
  try {
    const { texto } = await api(`/api/artigos/${st.art.id}/transcrever`, { method: "POST", body: fd, signal: pedido.signal });
    if (pedido.signal.aborted) return;
    if (!texto) { setEstado("pausado"); bip("erro"); return avisar("Não entendi. Tente de novo."); }
    await enviarPergunta(texto, st.gravandoTipo, pedido);
  } catch (e) {
    if (pedido.signal.aborted) return;
    setEstado("pausado"); bip("erro"); avisar("Erro: " + e.message, 7000);
  }
}

async function enviarPergunta(texto, tipo = "pergunta", pedido = null) {
  pausarLeitura();
  pedido = st.pedido = pedido || new AbortController();
  pedido.id = crypto.randomUUID();
  const temp = { tipo, seg: st.idx, texto, resposta: null };
  st.eventos.push(temp);
  desenharConversa();
  setEstado("pensando");
  try {
    const r = await api(`/api/artigos/${st.art.id}/perguntar`, { json: { texto, tipo, seg: st.idx, id: pedido.id }, signal: pedido.signal });
    if (pedido.signal.aborted) throw new DOMException("cancelado", "AbortError");
    st.pedido = null;
    st.eventos[st.eventos.indexOf(temp)] = r.evento;
    desenharConversa();
    carregarGrafo();
    desenharArtigo();
    if (r.audio) {
      tutor.src = r.audio;
      tutor.playbackRate = velocidade();
      setEstado("tutor");
      atualizarMidia(true);
      await tutor.play();
    } else {
      if (r.erro_voz) avisar("Resposta sem áudio: " + r.erro_voz, 7000);
      fimDaResposta();
    }
  } catch (e) {
    const i = st.eventos.indexOf(temp);
    if (i >= 0) st.eventos.splice(i, 1);
    desenharConversa();
    if (pedido.signal.aborted) return;
    setEstado("pausado"); bip("erro"); avisar("Erro: " + e.message, 8000);
  }
}

function fimDaResposta() {
  if (st.cfg.player.auto_continuar) { continuar(); return; }
  setEstado("pausado");
  bip("pronto");
  atualizarMidia();
}
tutor.addEventListener("ended", () => { if (st.estado === "tutor") fimDaResposta(); });

$("#form-digitar").addEventListener("submit", e => {
  e.preventDefault();
  const t = $("#digitar").value.trim();
  if (!t || ["pensando", "transcrevendo"].includes(st.estado)) return;
  $("#digitar").value = "";
  enviarPergunta(t);
});

function desenharConversa() {
  const el = $("#conversa");
  if (!st.eventos?.length) {
    el.innerHTML = `<p class="sutil pequeno">Suas perguntas, ideias e trechos marcados aparecem aqui.</p>`;
    return;
  }
  el.innerHTML = st.eventos.map(e => {
    const trecho = `<button data-ir="${e.seg}">trecho ${e.seg + 1}</button>`;
    if (e.tipo === "marcador") return `<div class="msg marcador">${ic("marcar")}Você marcou o ${trecho}</div>`;
    const rot = e.tipo === "ideia" ? "Sua ideia" : "Você";
    return `<div class="msg voce" ${e.n ? `id="ev-${e.n}"` : ""}><strong>${rot}:</strong> ${esc(e.texto)}<div class="meta">${trecho}</div></div>
      <div class="msg tutor">${e.resposta === null ? "<em class='sutil'>pensando…</em>" : esc(e.resposta)}
      ${e.n && e.resposta ? `<div class="meta"><button data-ouvir="${e.n}">${ic("play")}ouvir de novo</button></div>` : ""}</div>`;
  }).join("");
  el.scrollTop = el.scrollHeight;
}
$("#conversa").addEventListener("click", e => {
  const ir = e.target.closest("[data-ir]");
  if (ir) return tocar(+ir.dataset.ir);
  const ouvir = e.target.closest("[data-ouvir]");
  if (ouvir) {
    pausarLeitura();
    tutor.src = `/api/artigos/${st.art.id}/resposta/${ouvir.dataset.ouvir}`;
    tutor.playbackRate = velocidade();
    setEstado("tutor");
    tutor.play();
  }
});

// ------------------------------------------------------------------ notas
function desenharNotas() {
  const n = st.art?.notas;
  const el = $("#notas-estado");
  $("#gerar-notas").disabled = n?.estado === "gerando";
  if (!n) { el.textContent = ""; $("#notas-previa").classList.add("oculto"); return; }
  if (n.estado === "gerando") el.textContent = "Gerando… costuma levar de 1 a 3 minutos.";
  else if (n.estado === "erro") el.textContent = "Erro: " + n.erro;
  else if (n.estado === "pronto") {
    el.textContent = `Pronto (${n.gerado}): ${n.conceitos.length} conceitos — ${n.conceitos.join(", ")}.`;
    $("#notas-texto").textContent = n.markdown || "";
    $("#notas-previa").classList.toggle("oculto", !n.markdown);
    $("#gerar-notas").textContent = "Gerar de novo";
  }
}
$("#gerar-notas").addEventListener("click", async () => {
  await api(`/api/artigos/${st.art.id}/notas`, { method: "POST" });
  st.art.notas = { estado: "gerando" };
  desenharNotas();
});
$("#abrir-pasta").addEventListener("click", async () => {
  const r = await api("/api/abrir-pasta", { json: {} });
  avisar("Pasta: " + r.pasta, 5000);
});

// ------------------------------------------------------------------ Media Session (fones Bluetooth)
function atualizarMidia(resposta = false) {
  if (!("mediaSession" in navigator) || !st.art) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: resposta ? "Resposta do tutor" : (st.segs[st.idx]?.secao || st.roteiro?.titulo || "SophIA"),
    artist: st.roteiro?.titulo || "SophIA",
    album: "SophIA",
  });
}

function registrarMidia() {
  if (!("mediaSession" in navigator)) return;
  for (const acao of ["play", "pause", "nexttrack", "previoustrack", "stop"]) {
    try {
      navigator.mediaSession.setActionHandler(acao, () => entrada(`media:${acao}`));
    } catch {}
  }
}

// silêncio em loop para os botões do fone chegarem aqui durante a captura de atalhos
let silencio;
function tocarSilencio(ligar) {
  if (!silencio) {
    const sr = 8000, seg = 10, n = sr * seg, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
    w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVEfmt "); v.setUint32(16, 16, true);
    v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, sr, true);
    v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, "data"); v.setUint32(40, n * 2, true);
    silencio = new Audio(URL.createObjectURL(new Blob([buf], { type: "audio/wav" })));
    silencio.loop = true;
  }
  if (ligar) silencio.play().catch(() => {}); else silencio.pause();
}

// ------------------------------------------------------------------ entradas (teclado, mouse, mídia)
function entrada(codigo, ev) {
  if (st.capturando) {
    ev?.preventDefault();
    st.capturando(codigo);
    return true;
  }
  const at = (st.cfg?.atalhos || []).find(a => a.entrada === codigo);
  if (!at) return false;
  ev?.preventDefault();
  executar(at.acao);
  return true;
}

document.addEventListener("keydown", e => {
  if (st.capturando) {
    if (e.code === "Escape") { fecharCaptura(); e.preventDefault(); return; }
    return entrada(`key:${e.code}`, e);
  }
  if ($("#config").open) return;
  if (e.target.closest("input, textarea, select")) return;
  // Esc sempre cancela, mesmo que o atalho tenha sido removido da configuração
  if (e.code === "Escape" && !st.cfg?.atalhos.some(a => a.entrada === "key:Escape")) { executar("cancelar"); return; }
  if (e.repeat) { if (st.cfg?.atalhos.some(a => a.entrada === `key:${e.code}`)) e.preventDefault(); return; }
  entrada(`key:${e.code}`, e);
});
document.addEventListener("mousedown", e => {
  if (e.button === 0 || e.button === 2) return;
  if (!st.capturando && $("#config").open) return;
  entrada(`mouse:${e.button}`, e);
});
// impede que os botões laterais do mouse "voltem" a página
for (const tipo of ["mouseup", "auxclick"])
  document.addEventListener(tipo, e => { if (e.button === 3 || e.button === 4) e.preventDefault(); });

function rotuloEntrada(c) {
  const [tipo, v] = c.split(":");
  if (tipo === "key") {
    const nomes = { Space: "Espaço", ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓", Enter: "Enter" };
    return "Tecla " + (nomes[v] || v.replace(/^Key|^Digit/, ""));
  }
  if (tipo === "mouse") return "Mouse: " + ({ 1: "botão do meio", 3: "botão lateral de trás", 4: "botão lateral da frente" }[v] || `botão ${v}`);
  if (tipo === "media") return "Fone/mídia: " + ({ play: "play", pause: "pause", nexttrack: "próxima", previoustrack: "anterior", stop: "stop" }[v] || v);
  return c;
}

// ------------------------------------------------------------------ configurações
const dlg = $("#config");
let rascunhoAtalhos = [];

$("#abrir-config").addEventListener("click", abrirConfig);
$$(".abas button").forEach(b => b.addEventListener("click", () => {
  $$(".abas button").forEach(x => x.classList.toggle("ativa", x === b));
  $$("[data-painel]").forEach(p => p.classList.toggle("oculto", p.dataset.painel !== b.dataset.aba));
}));

function opcoes(sel, lista, atual, vazio) {
  sel.innerHTML = (vazio ? `<option value="">${vazio}</option>` : "") +
    lista.map(v => `<option value="${esc(v.id)}">${esc(v.nome)}${v.descricao ? " — " + esc(v.descricao) : ""}</option>`).join("");
  if (atual && !lista.some(v => v.id === atual)) sel.insertAdjacentHTML("beforeend", `<option value="${esc(atual)}">${esc(atual)}</option>`);
  sel.value = atual || "";
}

// ------------------------------------------------------------------ presença
// Avisa o servidor que esta aba está aberta; quando todas fecham, a SophIA se encerra sozinha.
const ABA = crypto.randomUUID();
const sinal = (fechada = false) => {
  const corpo = JSON.stringify({ aba: ABA, fechada });
  if (fechada) navigator.sendBeacon("/api/presenca", new Blob([corpo], { type: "application/json" }));
  else fetch("/api/presenca", { method: "POST", headers: { "Content-Type": "application/json" }, body: corpo }).catch(() => {});
};
sinal();
setInterval(sinal, 30000);
addEventListener("pagehide", () => sinal(true));
addEventListener("pageshow", e => { if (e.persisted) sinal(); });

// ------------------------------------------------------------------ tema (automático → claro → escuro)
const TEMAS = { auto: ["auto", "automático (segue o Windows)"], claro: ["sol", "claro"], escuro: ["lua", "escuro"] };
function aplicarTema(t) {
  if (t === "claro" || t === "escuro") { document.documentElement.dataset.tema = t; localStorage.setItem("tema", t); }
  else { delete document.documentElement.dataset.tema; localStorage.removeItem("tema"); t = "auto"; }
  $("#tema").innerHTML = ic(TEMAS[t][0]);
  $("#tema").title = `Tema: ${TEMAS[t][1]}. Clique para trocar.`;
}
aplicarTema(localStorage.getItem("tema") || "auto");
$("#tema").addEventListener("click", () => {
  const ordem = ["auto", "claro", "escuro"], atual = localStorage.getItem("tema") || "auto";
  aplicarTema(ordem[(ordem.indexOf(atual) + 1) % 3]);
});

$("#fechar-app").addEventListener("click", async () => {
  if (!confirm("Fechar a SophIA? A leitura para e o servidor é encerrado. Para abrir de novo, use o atalho da área de trabalho.")) return;
  pararTudo();
  if (st.art) await api(`/api/artigos/${st.art.id}/posicao`, { json: { seg: st.idx } }).catch(() => {});
  try { await api("/api/encerrar", { method: "POST" }); } catch {}
  document.body.innerHTML = `<div style="display:grid;place-items:center;height:100vh;text-align:center;font-family:system-ui">
    <div><h1>SophIA fechada</h1><p>Pode fechar esta aba. Para voltar, use o atalho na área de trabalho.</p></div></div>`;
  setTimeout(() => window.close(), 800);
});

async function abrirConfig() {
  const c = st.cfg = await api("/api/config");
  $$("input[name=tts-provedor]").forEach(r => r.checked = r.value === c.tts.provedor);
  $$("input[name=stt-provedor]").forEach(r => r.checked = r.value === c.stt.provedor);
  mostrarProvedor();
  $("#edge-velocidade").value = c.tts.edge_velocidade;
  $("#eleven-chave").value = "";
  $("#eleven-chave").placeholder = c.tts.eleven_chave_definida ? `chave salva (…${c.tts.eleven_chave_final}); cole outra para trocar` : "cole a chave aqui";
  $("#eleven-status").textContent = "";
  $("#eleven-modelo").value = c.tts.eleven_modelo;
  $("#eleven-velocidade").value = c.tts.eleven_velocidade;
  $("#eleven-estabilidade").value = c.tts.eleven_estabilidade;
  atualizarSaidas();
  $("#pausa-trechos").value = c.player.pausa_trechos_ms;
  $("#pausa-secoes").value = c.player.pausa_secoes_ms;
  $("#sons").checked = c.player.sons;
  $("#auto-continuar").checked = !!c.player.auto_continuar;
  $("#whisper-modelo").value = c.stt.whisper_modelo;
  $("#scribe-modelo").value = c.stt.eleven_modelo;
  $("#modo-leitura").value = c.llm.modo_leitura;
  $("#palavras").value = c.llm.palavras_resposta;
  desenharTarefasIA(c);
  $("#pasta-notas").value = c.notas.pasta;
  rascunhoAtalhos = structuredClone(c.atalhos);
  desenharAtalhos();
  $("#config-status").textContent = "";
  dlg.showModal();
  api("/api/edge/vozes").then(v => {
    opcoes($("#edge-voz"), v, c.tts.edge_voz);
    opcoes($("#edge-voz-tutor"), v, c.tts.edge_voz_tutor);
  }).catch(e => avisar("Vozes Edge: " + e.message));
  carregarVozesEleven();
  carregarMicrofones();
}

// ------------------------------------------------------------------ IA por tarefa
const TAREFAS_IA = {
  preparo: "Preparo do roteiro",
  tutor: "Tutor (perguntas)",
  notas: "Notas finais",
  grafo: "Grafo ao vivo",
};
let provedoresIA = null;

async function desenharTarefasIA(c) {
  $("#anthropic-chave").value = "";
  $("#anthropic-chave").placeholder = c.llm.anthropic_chave_final ? `chave salva (…${c.llm.anthropic_chave_final})` : "cole a chave aqui";
  $("#gemini-chave").value = "";
  $("#gemini-chave").placeholder = c.llm.gemini_chave_final ? `chave salva (…${c.llm.gemini_chave_final})` : "cole a chave aqui";
  $("#openai-chave").value = "";
  $("#openai-chave").placeholder = c.llm.openai_chave_final ? `chave salva (…${c.llm.openai_chave_final})` : "opcional";
  $("#openai-url").value = c.llm.openai_url || "";
  provedoresIA = await api("/api/ia/provedores").catch(() => null);
  if (!provedoresIA) return;
  $("#ia-estado").textContent = Object.values(provedoresIA)
    .map(p => `${p.nome.split(" (")[0]}: ${p.estado === "ok" ? "pronto" : p.estado}`).join(" · ");
  $("#tarefas-ia").innerHTML = Object.entries(TAREFAS_IA).map(([t, nome]) => `
    <div class="tarefa-ia" data-tarefa="${t}">
      <span class="nome">${nome}</span>
      <select class="t-provedor">${Object.entries(provedoresIA).map(([k, p]) => `<option value="${k}">${esc(p.nome)}</option>`).join("")}</select>
      <input class="t-modelo" list="modelos-${t}" placeholder="modelo (vazio = padrão)">
      <datalist id="modelos-${t}"></datalist>
      <select class="t-esforco"></select>
      <button type="button" class="botao fantasma t-testar">Testar</button>
      <span class="t-status"></span>
    </div>`).join("");
  for (const t of Object.keys(TAREFAS_IA)) {
    const el = $(`[data-tarefa="${t}"]`), cfgT = c.llm.tarefas[t] || {};
    el.querySelector(".t-provedor").value = cfgT.provedor || "claude";
    el.querySelector(".t-modelo").value = cfgT.modelo || "";
    preencherProvedor(el, cfgT.esforco || "");
  }
}

async function preencherProvedor(el, esforco = "") {
  const p = el.querySelector(".t-provedor").value, info = provedoresIA[p];
  const sel = el.querySelector(".t-esforco");
  sel.innerHTML = `<option value="">esforço padrão</option>` + info.esforcos.map(e => `<option value="${e}">${e}</option>`).join("");
  sel.value = info.esforcos.includes(esforco) ? esforco : "";
  const lista = el.querySelector("datalist");
  lista.innerHTML = info.modelos.map(m => `<option value="${m}">`).join("");
  if (p === "gemini" || p === "openai") {
    try {
      const ms = await api(`/api/ia/modelos?provedor=${p}`);
      lista.innerHTML = ms.map(m => `<option value="${esc(m)}">`).join("");
    } catch (e) { el.querySelector(".t-status").textContent = "Lista de modelos: " + e.message; }
  }
}

function lerTarefasIA() {
  const r = {};
  $$("#tarefas-ia [data-tarefa]").forEach(el => r[el.dataset.tarefa] = {
    provedor: el.querySelector(".t-provedor").value,
    modelo: el.querySelector(".t-modelo").value.trim(),
    esforco: el.querySelector(".t-esforco").value,
  });
  return r;
}

function lerChavesIA() {
  return {
    anthropic_chave: $("#anthropic-chave").value.trim(),
    gemini_chave: $("#gemini-chave").value.trim(),
    openai_chave: $("#openai-chave").value.trim(),
    openai_url: $("#openai-url").value.trim() || "https://api.openai.com/v1",
  };
}

$("#tarefas-ia").addEventListener("change", e => {
  if (!e.target.classList.contains("t-provedor")) return;
  const el = e.target.closest("[data-tarefa]");
  el.querySelector(".t-modelo").value = "";
  el.querySelector(".t-status").textContent = "";
  preencherProvedor(el);
});
$("#tarefas-ia").addEventListener("click", async e => {
  if (!e.target.classList.contains("t-testar")) return;
  const el = e.target.closest("[data-tarefa]"), aviso = el.querySelector(".t-status");
  aviso.textContent = "Testando…";
  try {
    st.cfg = await api("/api/config", { json: { llm: lerChavesIA() } });
    const r = await api("/api/ia/testar", { json: lerTarefasIA()[el.dataset.tarefa] });
    aviso.textContent = `Funcionou em ${r.segundos}s: ${r.resposta}`;
  } catch (err) { aviso.textContent = "Erro: " + err.message; }
});
$$("[data-apagar-ia]").forEach(b => b.addEventListener("click", async () => {
  if (!confirm("Apagar esta chave deste computador?")) return;
  st.cfg = await api("/api/config/apagar-chave-ia", { json: { provedor: b.dataset.apagarIa } });
  desenharTarefasIA(st.cfg);
}));

async function carregarVozesEleven() {
  const c = st.cfg;
  if (!c.tts.eleven_chave_definida) { opcoes($("#eleven-voz"), [], "", "salve a chave primeiro"); opcoes($("#eleven-voz-tutor"), [], "", "salve a chave primeiro"); return; }
  try {
    const v = await api("/api/elevenlabs/vozes");
    opcoes($("#eleven-voz"), v, c.tts.eleven_voz, "escolha uma voz");
    opcoes($("#eleven-voz-tutor"), v, c.tts.eleven_voz_tutor, "mesma do leitor");
  } catch (e) { $("#eleven-status").textContent = e.message; }
}

async function carregarMicrofones() {
  try {
    let devs = await navigator.mediaDevices.enumerateDevices();
    if (!devs.some(d => d.kind === "audioinput" && d.label)) {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true }).catch(() => null);
      s?.getTracks().forEach(t => t.stop());
      devs = await navigator.mediaDevices.enumerateDevices();
    }
    const mics = devs.filter(d => d.kind === "audioinput").map(d => ({ id: d.deviceId, nome: d.label || "microfone" }));
    opcoes($("#microfone"), mics.filter(m => m.id !== "default"), st.cfg.player.microfone || "", "padrão do sistema");
  } catch {}
}

function mostrarProvedor() {
  const p = $("input[name=tts-provedor]:checked")?.value || "edge";
  $$("[data-se]").forEach(el => el.classList.toggle("oculto", el.dataset.se !== p));
}
$$("input[name=tts-provedor]").forEach(r => r.addEventListener("change", mostrarProvedor));

function atualizarSaidas() {
  $("#eleven-vel-valor").textContent = (+$("#eleven-velocidade").value).toFixed(2);
  $("#eleven-est-valor").textContent = (+$("#eleven-estabilidade").value).toFixed(2);
}
$("#eleven-velocidade").addEventListener("input", atualizarSaidas);
$("#eleven-estabilidade").addEventListener("input", atualizarSaidas);

$("#eleven-testar").addEventListener("click", async () => {
  const chave = $("#eleven-chave").value.trim();
  $("#eleven-status").textContent = "Testando…";
  try {
    const r = await api("/api/elevenlabs/testar", { json: { chave } });
    const resta = r.limite != null ? (r.limite - r.usado).toLocaleString("pt-BR") : "?";
    $("#eleven-status").textContent = `Chave válida. Plano: ${r.plano}. Créditos restantes: ${resta} de ${(r.limite ?? 0).toLocaleString("pt-BR")}.`;
    if (chave) {
      st.cfg = await api("/api/config", { json: { tts: { eleven_chave: chave } } });
      $("#eleven-chave").value = "";
      $("#eleven-chave").placeholder = `chave salva (…${st.cfg.tts.eleven_chave_final})`;
      carregarVozesEleven();
    }
  } catch (e) { $("#eleven-status").textContent = e.message; }
});
$("#eleven-apagar").addEventListener("click", async () => {
  if (!confirm("Apagar a chave da ElevenLabs deste computador?")) return;
  st.cfg = await api("/api/config/apagar-chave", { method: "POST" });
  abrirConfig();
});

function lerFormulario() {
  return {
    tts: {
      provedor: $("input[name=tts-provedor]:checked")?.value || "edge",
      edge_voz: $("#edge-voz").value || st.cfg.tts.edge_voz,
      edge_voz_tutor: $("#edge-voz-tutor").value || st.cfg.tts.edge_voz_tutor,
      edge_velocidade: $("#edge-velocidade").value,
      eleven_chave: $("#eleven-chave").value.trim(),
      eleven_voz: $("#eleven-voz").value,
      eleven_voz_tutor: $("#eleven-voz-tutor").value,
      eleven_modelo: $("#eleven-modelo").value,
      eleven_velocidade: +$("#eleven-velocidade").value,
      eleven_estabilidade: +$("#eleven-estabilidade").value,
    },
    stt: {
      provedor: $("input[name=stt-provedor]:checked")?.value || "local",
      whisper_modelo: $("#whisper-modelo").value,
      eleven_modelo: $("#scribe-modelo").value.trim() || "scribe_v1",
    },
    llm: {
      modo_leitura: $("#modo-leitura").value,
      palavras_resposta: +$("#palavras").value || 120,
      tarefas: lerTarefasIA(),
      ...lerChavesIA(),
    },
    notas: { pasta: $("#pasta-notas").value.trim() || "cofre" },
    player: {
      pausa_trechos_ms: +$("#pausa-trechos").value,
      pausa_secoes_ms: +$("#pausa-secoes").value,
      sons: $("#sons").checked,
      auto_continuar: $("#auto-continuar").checked,
      microfone: $("#microfone").value,
    },
    atalhos: rascunhoAtalhos,
  };
}

async function salvarConfig() {
  const novo = lerFormulario();
  if (novo.tts.provedor === "elevenlabs" && !novo.tts.eleven_voz && !novo.tts.eleven_chave) {
    $("#config-status").textContent = "Para usar a ElevenLabs, salve a chave e escolha uma voz.";
    return false;
  }
  st.cfg = await api("/api/config", { json: novo });
  $("#config-status").textContent = "Salvo.";
  return true;
}
$("#config-salvar").addEventListener("click", async () => { if (await salvarConfig()) setTimeout(() => dlg.close(), 400); });

$$("[data-amostra]").forEach(b => b.addEventListener("click", async () => {
  if (!(await salvarConfig())) return;
  $("#config-status").textContent = "Gerando amostra…";
  try {
    const r = await fetch("/api/voz/amostra", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ papel: b.dataset.amostra }) });
    if (!r.ok) throw new Error((await r.json()).detail);
    const a = new Audio(URL.createObjectURL(await r.blob()));
    a.playbackRate = velocidade();
    a.play();
    $("#config-status").textContent = "";
  } catch (e) { $("#config-status").textContent = e.message; }
}));

function desenharAtalhos() {
  $("#atalhos").innerHTML = Object.entries(ACOES).map(([acao, info]) => {
    const chips = rascunhoAtalhos.map((a, i) => a.acao === acao
      ? `<span class="chip">${esc(rotuloEntrada(a.entrada))}<button type="button" data-tirar="${i}" title="Remover">${ic("x")}</button></span>` : "").join("");
    return `<div class="atalho"><div class="nome">${info.nome}${info.dica ? `<small>${info.dica}</small>` : ""}</div>
      <div class="chips">${chips}<button type="button" class="chip adicionar" data-adicionar="${acao}">+ adicionar</button></div></div>`;
  }).join("");
}

$("#atalhos").addEventListener("click", e => {
  const t = e.target.closest("[data-tirar]");
  if (t) { rascunhoAtalhos.splice(+t.dataset.tirar, 1); desenharAtalhos(); return; }
  const a = e.target.closest("[data-adicionar]");
  if (a) abrirCaptura(a.dataset.adicionar);
});
$("#atalhos-padrao").addEventListener("click", async () => {
  // lista vazia faz o servidor voltar ao padrão
  st.cfg = await api("/api/config", { json: { atalhos: [] } });
  rascunhoAtalhos = structuredClone(st.cfg.atalhos);
  desenharAtalhos();
});

function abrirCaptura(acao) {
  $("#captura").classList.remove("oculto");
  tocarSilencio(true);
  // ignora o clique que abriu a captura
  setTimeout(() => {
    st.capturando = codigo => {
      if (codigo === "mouse:0") return;
      rascunhoAtalhos = rascunhoAtalhos.filter(a => a.entrada !== codigo);
      rascunhoAtalhos.push({ acao, entrada: codigo });
      fecharCaptura();
      desenharAtalhos();
    };
  }, 150);
}
function fecharCaptura() {
  st.capturando = null;
  tocarSilencio(false);
  $("#captura").classList.add("oculto");
}

// ------------------------------------------------------------------ início
(async function iniciar() {
  st.cfg = await api("/api/config");
  $("#velocidade").value = st.cfg.player.velocidade;
  $("#velocidade").dispatchEvent(new Event("input"));
  clearTimeout(st.velTimer);
  registrarMidia();
  const id = location.hash.slice(1);
  if (id) abrirArtigo(id).catch(abrirBiblioteca); else abrirBiblioteca();
  if (!st.cfg.configurado) {           // primeiro uso: escolher a IA antes de tudo
    await abrirConfig();
    $('[data-aba="ia"]').click();
    $("#boas-vindas").classList.remove("oculto");
  }
})();
window.addEventListener("hashchange", () => {
  const id = location.hash.slice(1);
  if (id && id !== st.art?.id) abrirArtigo(id).catch(abrirBiblioteca);
});

// ------------------------------------------------------------------ painel lateral (abas)
function abrirPainel(nome) {
  $$(".painel-abas [data-painel]").forEach(b => b.classList.toggle("ativa", b.dataset.painel === nome));
  $$("[data-corpo]").forEach(c => c.classList.toggle("oculto", c.dataset.corpo !== nome));
  localStorage.setItem("painel", nome);
  if (nome === "grafo") { carregarGrafo(); grafo.ajustar = true; animarGrafo(); }
  if (nome === "conversa") { const c = $("#conversa"); c.scrollTop = c.scrollHeight; }
}
$$(".painel-abas [data-painel]").forEach(b => b.addEventListener("click", () => abrirPainel(b.dataset.painel)));
$("#ampliar-painel").addEventListener("click", () => {
  const larga = document.querySelector(".colunas").classList.toggle("painel-largo");
  $("#ampliar-painel").innerHTML = ic(larga ? "reduzir" : "ampliar");
  $("#ampliar-painel").title = larga ? "Reduzir painel" : "Ampliar painel";
  grafo.ajustar = true; animarGrafo();
});

// ------------------------------------------------------------------ grafo ao vivo
const grafo = { nos: new Map(), arestas: [], zoom: 1, px: 0, py: 0, calor: 0, sel: null, ajustar: true, timer: null, raf: 0 };
const NS = "http://www.w3.org/2000/svg";

function grafoNovoArtigo() {
  grafo.nos = new Map(); grafo.arestas = []; grafo.sel = null; grafo.ajustar = true;
  $("#grafo-detalhe").classList.add("oculto");
  carregarGrafo(true);
  abrirPainel(localStorage.getItem("painel") || "conversa");
}

async function carregarGrafo(atualizarPendentes = false) {
  if (!st.art) return;
  const aid = st.art.id;
  const url = `/api/artigos/${aid}/grafo` + (atualizarPendentes ? "/atualizar" : "");
  const d = await api(url, atualizarPendentes ? { method: "POST" } : {}).catch(() => null);
  if (!d || st.art?.id !== aid) return;
  const ultimo = Math.max(0, ...Object.values(d.nos).flatMap(n => n.eventos));
  for (const [id, n] of Object.entries(d.nos)) {
    const velho = grafo.nos.get(id);
    if (velho) Object.assign(velho, n, { novo: n.eventos.includes(ultimo) });
    else {
      // nasce perto de um vizinho, para o desenho não pular
      const viz = d.arestas.find(a => a.a === id && grafo.nos.has(a.b) || a.b === id && grafo.nos.has(a.a));
      const v = viz && grafo.nos.get(viz.a === id ? viz.b : viz.a);
      grafo.nos.set(id, { ...n, id, novo: n.eventos.includes(ultimo),
        x: (v?.x ?? 0) + (Math.random() - .5) * 60, y: (v?.y ?? 0) + (Math.random() - .5) * 60, vx: 0, vy: 0 });
      grafo.calor = 1;
    }
  }
  grafo.arestas = d.arestas.filter(a => grafo.nos.has(a.a) && grafo.nos.has(a.b));
  const qtd = grafo.nos.size;
  $("#grafo-contador").textContent = qtd ? qtd : "";
  $("#grafo-estado").textContent = d.atualizando || d.pendentes
    ? `Incluindo suas últimas perguntas no grafo… (${d.pendentes} na fila)`
    : qtd ? `${qtd} conceitos e ${grafo.arestas.length} ligações, tirados das suas ${new Set(Object.values(d.nos).flatMap(n => n.eventos)).size} perguntas. Clique num conceito para ver o que você entendeu.`
          : "O grafo cresce a cada pergunta: os conceitos que você foi entendendo e como se ligam. Faça a primeira pergunta para começar.";
  clearTimeout(grafo.timer);
  if (d.atualizando || d.pendentes) grafo.timer = setTimeout(() => carregarGrafo(), 2500);
  animarGrafo();
}

function simular() {
  const nos = [...grafo.nos.values()], k = grafo.calor;
  for (let i = 0; i < nos.length; i++) {
    const a = nos[i];
    for (let j = i + 1; j < nos.length; j++) {
      const b = nos[j];
      let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy || .01;
      const f = 14000 / d2, d = Math.sqrt(d2);
      dx /= d; dy /= d;
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    }
    a.vx -= a.x * .006; a.vy -= a.y * .006;          // puxa para o centro
  }
  for (const l of grafo.arestas) {
    const a = grafo.nos.get(l.a), b = grafo.nos.get(l.b);
    const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || .01, f = (d - 150) * .02;
    a.vx += dx / d * f; a.vy += dy / d * f; b.vx -= dx / d * f; b.vy -= dy / d * f;
  }
  for (const n of nos) {
    if (n.preso) { n.vx = n.vy = 0; continue; }
    n.x += Math.max(-12, Math.min(12, n.vx * k)); n.y += Math.max(-12, Math.min(12, n.vy * k));
    n.vx *= .55; n.vy *= .55;
  }
  grafo.calor = Math.max(0, k - .006);
}

function raio(n) { return 7 + 4 * Math.sqrt(n.eventos.length); }

function animarGrafo() {
  if (grafo.raf || $('[data-corpo="grafo"]').classList.contains("oculto")) return;
  const passo = () => {
    grafo.raf = 0;
    if (grafo.calor > 0) for (let i = 0; i < 3; i++) simular();
    desenharGrafo();
    if (grafo.calor > 0 && !$('[data-corpo="grafo"]').classList.contains("oculto")) grafo.raf = requestAnimationFrame(passo);
  };
  if (grafo.calor <= 0) grafo.calor = .4;
  grafo.raf = requestAnimationFrame(passo);
}

function enquadrar(w, h) {
  const nos = [...grafo.nos.values()];
  if (!nos.length) { grafo.zoom = 1; grafo.px = w / 2; grafo.py = h / 2; return; }
  const xs = nos.map(n => n.x), ys = nos.map(n => n.y);
  const [x0, x1, y0, y1] = [Math.min(...xs) - 110, Math.max(...xs) + 110, Math.min(...ys) - 40, Math.max(...ys) + 50];
  grafo.zoom = Math.max(.45, Math.min(1.6, w / (x1 - x0), h / (y1 - y0)));
  grafo.px = w / 2 - (x0 + x1) / 2 * grafo.zoom; grafo.py = h / 2 - (y0 + y1) / 2 * grafo.zoom;
}

function desenharGrafo() {
  const svg = $("#grafo-svg"), w = svg.clientWidth, h = svg.clientHeight;
  if (!w) return;
  if (grafo.ajustar) { enquadrar(w, h); if (grafo.calor < .2) grafo.ajustar = false; }
  const sel = grafo.sel, vizinhos = new Set();
  if (sel) grafo.arestas.forEach(a => { if (a.a === sel) vizinhos.add(a.b); if (a.b === sel) vizinhos.add(a.a); });
  const fs = 11.5 / Math.min(grafo.zoom, 1);       // rótulos sempre legíveis, mesmo afastado
  let html = `<g transform="translate(${grafo.px},${grafo.py}) scale(${grafo.zoom})" style="--fs:${fs}px">`;
  for (const l of grafo.arestas) {
    const a = grafo.nos.get(l.a), b = grafo.nos.get(l.b), ativo = sel && (l.a === sel || l.b === sel);
    html += `<line class="aresta${ativo ? " ativa" : sel ? " apagada" : ""}" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>`;
    if (ativo && l.rel) html += `<text class="rel" x="${(a.x + b.x) / 2}" y="${(a.y + b.y) / 2 - 4}">${esc(l.rel)}</text>`;
  }
  for (const n of grafo.nos.values()) {
    const cls = ["no", n.novo && "novo", sel === n.id && "sel", sel && sel !== n.id && !vizinhos.has(n.id) && "apagado"].filter(Boolean).join(" ");
    html += `<g class="${cls}" data-no="${n.id}" transform="translate(${n.x},${n.y})">
      <circle r="${raio(n)}"/><text y="${raio(n) + fs + 2}">${esc(n.rotulo)}</text></g>`;
  }
  svg.innerHTML = html + "</g>";
}

function detalheNo(id) {
  grafo.sel = id;
  const el = $("#grafo-detalhe");
  const n = grafo.nos.get(id);
  if (!n) { el.classList.add("oculto"); desenharGrafo(); return; }
  const nome = x => grafo.nos.get(x)?.rotulo || "";
  const ligs = grafo.arestas.filter(a => a.a === id || a.b === id)
    .map(a => a.a === id ? `${esc(a.rel || "liga a")} <button data-no-ir="${a.b}">${esc(nome(a.b))}</button>`
                         : `<button data-no-ir="${a.a}">${esc(nome(a.a))}</button> ${esc(a.rel || "liga a")} isto`);
  el.innerHTML = `<header><h4>${esc(n.rotulo)}</h4><button class="icone" data-fechar-no title="Fechar">${ic("x")}</button></header>
    ${n.resumos.map(r => `<p>${esc(r.texto)} <button class="ver-pergunta" data-ver-ev="${r.n}">pergunta ${r.n}</button></p>`).join("")}
    ${ligs.length ? `<p class="sutil pequeno">Ligações: ${ligs.join(" · ")}</p>` : ""}`;
  el.classList.remove("oculto");
  desenharGrafo();
}

// interação: arrastar nós, mover e dar zoom no fundo
(() => {
  const svg = $("#grafo-svg");
  let arraste = null;
  const ponto = e => { const r = svg.getBoundingClientRect(); return [(e.clientX - r.left - grafo.px) / grafo.zoom, (e.clientY - r.top - grafo.py) / grafo.zoom]; };
  svg.addEventListener("pointerdown", e => {
    const g = e.target.closest("[data-no]");
    svg.setPointerCapture(e.pointerId);
    grafo.ajustar = false;
    if (g) { const n = grafo.nos.get(g.dataset.no); n.preso = true; arraste = { n, moveu: false, cx: e.clientX, cy: e.clientY }; }
    else arraste = { fundo: true, x: e.clientX, y: e.clientY, px: grafo.px, py: grafo.py, moveu: false, cx: e.clientX, cy: e.clientY };
  });
  svg.addEventListener("pointermove", e => {
    if (!arraste) return;
    if (!arraste.moveu && Math.hypot(e.clientX - arraste.cx, e.clientY - arraste.cy) < 5) return;
    arraste.moveu = true;
    if (arraste.n) { [arraste.n.x, arraste.n.y] = ponto(e); grafo.calor = Math.max(grafo.calor, .3); animarGrafo(); }
    else { grafo.px = arraste.px + e.clientX - arraste.x; grafo.py = arraste.py + e.clientY - arraste.y; desenharGrafo(); }
  });
  svg.addEventListener("pointerup", () => {
    if (!arraste) return;
    if (arraste.n) { arraste.n.preso = false; if (!arraste.moveu) detalheNo(arraste.n.id); }
    else if (!arraste.moveu && grafo.sel) detalheNo(null);
    arraste = null;
  });
  svg.addEventListener("wheel", e => {
    e.preventDefault();
    const r = svg.getBoundingClientRect(), f = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    grafo.ajustar = false;
    grafo.px = mx - (mx - grafo.px) * f; grafo.py = my - (my - grafo.py) * f; grafo.zoom *= f;
    desenharGrafo();
  }, { passive: false });
  $$("[data-zoom]").forEach(b => b.addEventListener("click", () => {
    const f = +b.dataset.zoom, svgR = svg.getBoundingClientRect();
    if (!f) { grafo.ajustar = true; desenharGrafo(); grafo.ajustar = false; return; }
    const mx = svgR.width / 2, my = svgR.height / 2;
    grafo.ajustar = false;
    grafo.px = mx - (mx - grafo.px) * f; grafo.py = my - (my - grafo.py) * f; grafo.zoom *= f;
    desenharGrafo();
  }));
  $("#grafo-detalhe").addEventListener("click", e => {
    if (e.target.closest("[data-fechar-no]")) return detalheNo(null);
    const ir = e.target.closest("[data-no-ir]");
    if (ir) return detalheNo(ir.dataset.noIr);
    const ver = e.target.closest("[data-ver-ev]");
    if (ver) {
      abrirPainel("conversa");
      const m = $(`#ev-${ver.dataset.verEv}`);
      if (m) { m.scrollIntoView({ block: "center", behavior: "smooth" }); m.classList.add("piscar"); setTimeout(() => m.classList.remove("piscar"), 1600); }
    }
  });
  new ResizeObserver(() => { grafo.ajustar = true; desenharGrafo(); }).observe(svg);
})();

// ------------------------------------------------------------------ biblioteca recolhível
function recolherBiblioteca(fechada) {
  $("#biblioteca").classList.toggle("fechada", fechada);
  $("#recolher-biblioteca").setAttribute("aria-expanded", String(!fechada));
  $("#dica-recolher").textContent = fechada ? "mostrar" : "ocultar";
  localStorage.setItem("biblioteca-fechada", fechada ? "1" : "");
}
recolherBiblioteca(!!localStorage.getItem("biblioteca-fechada"));
$("#recolher-biblioteca").addEventListener("click",
  () => recolherBiblioteca(!$("#biblioteca").classList.contains("fechada")));
