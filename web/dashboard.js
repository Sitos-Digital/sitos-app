const views = [
  ["visao-geral", "Visão geral"],
  ["publicacoes-campanhas", "Publicações e campanhas"],
  ["landing-pages", "Landing pages"],
  ["leads-vendas", "Leads e vendas"],
  ["lembretes-manutencao", "Lembretes e manutenção"],
];

let currentView = views[0][0];

const navigation = document.getElementById("views");
const form = document.getElementById("filters");
const status = document.getElementById("status");
const summary = document.getElementById("summary");
const body = document.querySelector("#report tbody");
const token = document.getElementById("token");
const loginButton = document.getElementById("login");
const logoutButton = document.getElementById("logout");

for (const [slug, label] of views) {
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.view = slug;
  button.textContent = label;
  button.setAttribute("aria-current", String(slug === currentView));
  button.addEventListener("click", () => {
    currentView = slug;
    for (const item of navigation.querySelectorAll("button")) {
      item.setAttribute("aria-current", String(item.dataset.view === currentView));
    }
    load();
  });
  navigation.appendChild(button);
}

function query() {
  const params = new URLSearchParams();
  for (const [key, value] of new FormData(form)) {
    if (String(value).trim()) params.set(key, String(value).trim());
  }
  return params;
}

function cell(value) {
  return value === null || value === undefined || value === "" ? "—" : String(value);
}

function headers(accept) {
  return { Accept: accept, "X-CSRF-Protection": "1" };
}

async function signIn() {
  const accessToken = token.value.trim();
  if (!accessToken) {
    status.textContent = "Informe o token OIDC para entrar.";
    return;
  }
  status.textContent = "Abrindo sessão…";
  try {
    const response = await fetch("/v1/auth/session", {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    if (!response.ok) {
      const payload = await response.json();
      status.textContent = payload.message || `Erro ${response.status}`;
      return;
    }
    token.value = "";
    status.textContent = "";
    load();
  } catch (error) {
    status.textContent = "Não foi possível abrir a sessão.";
  }
}

async function signOut() {
  status.textContent = "Encerrando sessão…";
  try {
    await fetch("/v1/auth/session", {
      method: "DELETE",
      headers: { "X-CSRF-Protection": "1" },
    });
    body.replaceChildren();
    status.textContent = "Sessão encerrada.";
  } catch (error) {
    status.textContent = "Não foi possível encerrar a sessão.";
  }
}

function render(report) {
  summary.replaceChildren();
  for (const [label, value] of [
    ["Visão", report.titulo],
    ["Papel", report.papel],
    ["Janela", `${report.window_start} a ${report.window_end}`],
    ["Atualizado em", cell(report.ultima_atualizacao)],
    ["Convertendo até", `+${report.conversion_window_days}d`],
  ]) {
    const item = document.createElement("span");
    item.textContent = `${label}: ${value}`;
    summary.appendChild(item);
  }

  body.replaceChildren();
  for (const row of report.rows) {
    const dimensions = Object.entries(row.dimensoes || {})
      .map(([key, value]) => `${key}: ${cell(value)}`)
      .join(" · ");
    const metrics = row.metricas && row.metricas.length
      ? row.metricas
      : [{ rotulo: "Lead individual", valor: "", acao: "Acesso restrito ao responsável autorizado." }];
    for (const metric of metrics) {
      const tr = document.createElement("tr");
      for (const value of [
        dimensions,
        metric.rotulo,
        cell(metric.valor),
        cell(metric.numerador),
        cell(metric.denominador),
        cell(metric.janela),
        cell(metric.status),
        cell(metric.origem),
        cell(metric.coletado_em),
        cell(metric.acao),
      ]) {
        const td = document.createElement("td");
        td.textContent = value;
        tr.appendChild(td);
      }
      body.appendChild(tr);
    }
  }
}

async function load() {
  status.textContent = "Carregando…";
  try {
    const response = await fetch(`/v1/dashboard/${currentView}?${query()}`, {
      headers: headers("application/json"),
    });
    const payload = await response.json();
    if (!response.ok) {
      status.textContent = payload.message || `Erro ${response.status}`;
      body.replaceChildren();
      return;
    }
    status.textContent = "";
    render(payload);
  } catch (error) {
    status.textContent = "Não foi possível consultar a API.";
  }
}

async function exportCsv() {
  status.textContent = "Gerando CSV…";
  try {
    const response = await fetch(`/v1/dashboard/${currentView}/export?${query()}`, {
      headers: headers("text/csv"),
    });
    if (!response.ok) {
      const payload = await response.json();
      status.textContent = payload.message || `Erro ${response.status}`;
      return;
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `dashboard-${currentView}.csv`;
    link.click();
    URL.revokeObjectURL(url);
    status.textContent = "";
  } catch (error) {
    status.textContent = "Não foi possível exportar o CSV.";
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  load();
});
document.getElementById("export").addEventListener("click", exportCsv);
loginButton.addEventListener("click", signIn);
logoutButton.addEventListener("click", signOut);
load();
