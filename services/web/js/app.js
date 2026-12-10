import { equipmentApi, loanApi, onServedBy } from "./api.js";
import { EQUIPMENT_STATUS, daysFromToday, formatDate, loanDisplayStatus, todayJakarta } from "./format.js";
import {
  clearForm, confirmAction, h, setBusy, showContent, showError, showSkeleton, showState, toast, wireValidation,
} from "./ui.js";

const $ = (id) => document.getElementById(id);

// ---------- header: which EC2 instance answered ----------

onServedBy((id) => {
  $("served-by-id").textContent = id;
  $("served-by").hidden = false;
});

// ---------- tabs (state in the URL hash) ----------

const TABS = ["peminjaman", "alat"];
const loaders = { peminjaman: loadLoanView, alat: loadEquipmentView };

function currentTab() {
  const tab = location.hash.slice(1);
  return TABS.includes(tab) ? tab : "peminjaman";
}

function renderTab() {
  const active = currentTab();
  for (const tab of TABS) {
    $(`view-${tab}`).hidden = tab !== active;
    const link = document.querySelector(`[data-tab="${tab}"]`);
    if (tab === active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  loaders[active]();
}

window.addEventListener("hashchange", renderTab);

function badge({ label, tone }) {
  return h("span", { class: `badge badge-${tone}` }, label);
}

// =====================================================================
// Peminjaman
// =====================================================================

const loanForm = $("loan-form");
const loanSelect = $("loan-equipment");
const loanDue = $("loan-due");

const validateLoan = wireValidation(loanForm, {
  "loan-equipment": (v) => (v ? null : "Pilih alat yang akan dipinjam."),
  "loan-borrower": (v) => (v ? null : "Isi nama peminjam."),
  "loan-niu": (v) => (v ? null : "Isi NIU peminjam."),
  "loan-due": (v) => {
    if (!v) return "Pilih tanggal kembali.";
    if (v < todayJakarta()) return "Tanggal kembali tidak boleh sebelum hari ini.";
    return null;
  },
});

async function loadAvailableEquipment() {
  loanSelect.disabled = true;
  loanSelect.replaceChildren(h("option", { value: "" }, "Memuat daftar alat…"));
  try {
    const { items } = await equipmentApi.list("AVAILABLE");
    loanSelect.replaceChildren(
      h("option", { value: "" }, items.length ? "Pilih alat" : "Belum ada alat yang tersedia"),
      ...items.map((e) => h("option", { value: e.equipmentId }, `${e.name} (${e.category})`)),
    );
    loanSelect.disabled = items.length === 0;
    $("loan-equipment-hint").textContent = items.length
      ? "Hanya alat yang sedang tersedia yang bisa dipilih."
      : "Tambahkan alat di tab Alat, atau tandai kembali peminjaman yang sudah selesai.";
  } catch (err) {
    loanSelect.replaceChildren(h("option", { value: "" }, "Daftar alat belum bisa dimuat"));
    toast(err.message, { tone: "error", action: { label: "Coba lagi", onclick: loadAvailableEquipment } });
  }
}

async function loadLoans() {
  const region = $("loan-list");
  showSkeleton(region);
  try {
    const { items } = await loanApi.list();
    if (items.length === 0) {
      showState(region, {
        kind: "empty",
        title: "Belum ada peminjaman",
        body: "Peminjaman yang disimpan lewat formulir Pinjam alat akan muncul di sini.",
      });
      return;
    }
    showContent(region, h("ul", { class: "rows" }, items.map(loanRow)));
  } catch (err) {
    showError(region, err, loadLoans);
  }
}

function loanRow(loan) {
  const status = loanDisplayStatus(loan);
  const active = loan.status !== "RETURNED";
  const meta = [
    `${loan.borrowerName}, NIU ${loan.borrowerId}`,
    `Dipinjam ${formatDate(loan.loanDate)}, kembali ${formatDate(loan.dueDate)}`,
  ];
  return h("li", { class: "row" },
    h("div", { class: "row-main" },
      h("p", { class: "row-title" }, loan.equipmentName, " ", badge(status)),
      ...meta.map((m) => h("p", { class: "row-meta" }, m)),
      loan.notes ? h("p", { class: "row-meta row-notes" }, loan.notes) : null,
    ),
    h("div", { class: "row-actions" },
      active
        ? h("button", {
            class: "btn btn-secondary btn-small", type: "button",
            onclick: (e) => markReturned(loan, e.currentTarget),
          }, h("span", { class: "btn-label" }, "Tandai kembali"))
        : null,
      h("button", {
        class: "btn btn-ghost-danger btn-small", type: "button",
        onclick: () => deleteLoan(loan),
      }, "Hapus"),
    ),
  );
}

async function markReturned(loan, button) {
  setBusy(button, true, "Menyimpan…");
  try {
    await loanApi.markReturned(loan.loanId);
    toast(`${loan.equipmentName} ditandai kembali.`);
    await Promise.all([loadLoans(), loadAvailableEquipment()]);
  } catch (err) {
    setBusy(button, false);
    toast(err.message, { tone: "error", action: { label: "Coba lagi", onclick: () => markReturned(loan, button) } });
  }
}

async function deleteLoan(loan) {
  const done = await confirmAction({
    title: `Hapus peminjaman ${loan.equipmentName}?`,
    body: loan.status === "RETURNED"
      ? "Catatan peminjaman ini akan hilang dari daftar dan tidak bisa dikembalikan."
      : "Catatan peminjaman ini akan hilang dan alatnya kembali tersedia. Tindakan ini tidak bisa dibatalkan.",
    confirmLabel: "Hapus peminjaman",
    busyLabel: "Menghapus…",
    run: () => loanApi.remove(loan.loanId),
  });
  if (done) {
    toast("Peminjaman dihapus.");
    await Promise.all([loadLoans(), loadAvailableEquipment()]);
  }
}

loanForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!validateLoan()) return;
  const button = loanForm.querySelector("button[type=submit]");
  const data = Object.fromEntries(new FormData(loanForm));
  setBusy(button, true, "Menyimpan…");
  try {
    const loan = await loanApi.create({
      equipmentId: data.equipmentId,
      borrowerName: data.borrowerName.trim(),
      borrowerId: data.borrowerId.trim(),
      dueDate: data.dueDate,
      notes: data.notes.trim(),
    });
    toast(`Peminjaman ${loan.equipmentName} disimpan.`);
    clearForm(loanForm);
    loanDue.value = daysFromToday(7);
    await Promise.all([loadLoans(), loadAvailableEquipment()]);
  } catch (err) {
    // Form keeps its input so the user can retry.
    toast(err.message, { tone: "error" });
    if (err.kind === "conflict" || err.kind === "not_found") loadAvailableEquipment();
  } finally {
    setBusy(button, false);
  }
});

function loadLoanView() {
  loanDue.min = todayJakarta();
  if (!loanDue.value) loanDue.value = daysFromToday(7);
  loadLoans();
  loadAvailableEquipment();
}

// =====================================================================
// Alat
// =====================================================================

const equipmentForm = $("equipment-form");

const validateEquipment = wireValidation(equipmentForm, {
  "equipment-name": (v) => (v ? null : "Isi nama alat."),
  "equipment-category": (v) => (v ? null : "Isi kategori alat."),
});

async function loadEquipment() {
  const region = $("equipment-list");
  showSkeleton(region);
  try {
    const { items } = await equipmentApi.list();
    if (items.length === 0) {
      showState(region, {
        kind: "empty",
        title: "Belum ada alat",
        body: "Tambahkan alat pertama lewat formulir Tambah alat.",
      });
      return;
    }
    showContent(region, h("ul", { class: "rows" }, items.map(equipmentRow)));
  } catch (err) {
    showError(region, err, loadEquipment);
  }
}

function equipmentRow(item) {
  const borrowed = item.status === "BORROWED";
  const inMaintenance = item.status === "MAINTENANCE";
  return h("li", { class: "row" },
    h("div", { class: "row-main" },
      h("p", { class: "row-title" }, item.name, " ", badge(EQUIPMENT_STATUS[item.status])),
      h("p", { class: "row-meta" }, item.category),
    ),
    h("div", { class: "row-actions" },
      h("button", {
        class: "btn btn-secondary btn-small", type: "button", disabled: borrowed,
        title: borrowed ? "Alat sedang dipinjam" : null,
        onclick: (e) => toggleMaintenance(item, e.currentTarget),
      }, h("span", { class: "btn-label" }, inMaintenance ? "Tandai tersedia" : "Tandai perawatan")),
      h("button", {
        class: "btn btn-ghost-danger btn-small", type: "button", disabled: borrowed,
        title: borrowed ? "Alat sedang dipinjam" : null,
        onclick: () => deleteEquipment(item),
      }, "Hapus"),
    ),
  );
}

async function toggleMaintenance(item, button) {
  const next = item.status === "MAINTENANCE" ? "AVAILABLE" : "MAINTENANCE";
  setBusy(button, true, "Menyimpan…");
  try {
    await equipmentApi.setStatus(item.equipmentId, next);
    toast(next === "MAINTENANCE" ? `${item.name} ditandai perawatan.` : `${item.name} ditandai tersedia.`);
    await loadEquipment();
  } catch (err) {
    setBusy(button, false);
    toast(err.message, { tone: "error" });
  }
}

async function deleteEquipment(item) {
  const done = await confirmAction({
    title: `Hapus alat ${item.name}?`,
    body: "Alat ini akan hilang dari daftar dan tidak bisa dipinjam lagi. Tindakan ini tidak bisa dibatalkan.",
    confirmLabel: "Hapus alat",
    busyLabel: "Menghapus…",
    run: () => equipmentApi.remove(item.equipmentId),
  });
  if (done) {
    toast("Alat dihapus.");
    await loadEquipment();
  }
}

equipmentForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!validateEquipment()) return;
  const button = equipmentForm.querySelector("button[type=submit]");
  const data = Object.fromEntries(new FormData(equipmentForm));
  setBusy(button, true, "Menyimpan…");
  try {
    const item = await equipmentApi.create({ name: data.name.trim(), category: data.category.trim() });
    toast(`${item.name} disimpan.`);
    clearForm(equipmentForm);
    $("equipment-name").focus();
    await loadEquipment();
  } catch (err) {
    toast(err.message, { tone: "error" });
  } finally {
    setBusy(button, false);
  }
});

function loadEquipmentView() {
  loadEquipment();
}

renderTab();
