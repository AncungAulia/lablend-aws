// The only place that talks to the network. Same origin: the ALB routes
// /loans and /equipment to the API containers.

const TIMEOUT_MS = 10_000;
const listeners = new Set();

/** Subscribe to the EC2 instance id that served each response (X-Served-By). */
export function onServedBy(fn) {
  listeners.add(fn);
}

export class ApiError extends Error {
  constructor(kind, status, message) {
    super(message);
    this.kind = kind; // offline | validation | not_found | conflict | unavailable | unknown
    this.status = status;
  }
}

const MESSAGES = {
  offline: "Perangkat sedang offline. Periksa koneksi, lalu coba lagi.",
  validation: "Isian belum lengkap atau formatnya salah. Periksa isian, lalu coba lagi.",
  not_found: "Data tidak ditemukan. Mungkin sudah dihapus, muat ulang daftar.",
  conflict: "Permintaan bentrok dengan data terbaru. Muat ulang daftar, lalu coba lagi.",
  unavailable: "Layanan sedang tidak tersedia. Tunggu sebentar, lalu coba lagi.",
  unknown: "Permintaan gagal diproses. Coba lagi beberapa saat lagi.",
};

function kindFor(status) {
  if (status === 400 || status === 413) return "validation";
  if (status === 404) return "not_found";
  if (status === 409) return "conflict";
  if (status >= 500) return "unavailable";
  return "unknown";
}

/**
 * @param {string} path e.g. "/loans"
 * @param {{method?: string, body?: object, messages?: Record<string,string>}} options
 *        messages overrides the default text per error kind for this call.
 */
export async function api(path, { method = "GET", body, messages = {} } = {}) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (err) {
    const kind = err.name === "TimeoutError" || navigator.onLine ? "unavailable" : "offline";
    throw new ApiError(kind, 0, messages[kind] ?? MESSAGES[kind]);
  }

  const servedBy = res.headers.get("X-Served-By");
  if (servedBy) listeners.forEach((fn) => fn(servedBy));

  if (!res.ok) {
    const kind = kindFor(res.status);
    throw new ApiError(kind, res.status, messages[kind] ?? MESSAGES[kind]);
  }
  return res.json();
}

export const equipmentApi = {
  list: (status) => api(status ? `/equipment?status=${encodeURIComponent(status)}` : "/equipment"),
  create: (body) => api("/equipment", { method: "POST", body }),
  setStatus: (id, status) =>
    api(`/equipment/${id}`, {
      method: "PUT",
      body: { status },
      messages: { conflict: "Status alat tidak bisa diubah saat ini. Muat ulang daftar." },
    }),
  remove: (id) =>
    api(`/equipment/${id}`, {
      method: "DELETE",
      messages: { conflict: "Alat ini sedang dipinjam. Tandai peminjamannya kembali dulu, lalu hapus alat." },
    }),
};

export const loanApi = {
  list: () => api("/loans"),
  create: (body) =>
    api("/loans", {
      method: "POST",
      body,
      messages: {
        conflict: "Alat ini baru saja dipinjam orang lain. Pilih alat lain.",
        not_found: "Alat tidak ditemukan. Muat ulang daftar alat.",
        unavailable: "Layanan alat sedang tidak tersedia, peminjaman belum tersimpan. Coba lagi sebentar lagi.",
      },
    }),
  markReturned: (id) =>
    api(`/loans/${id}`, {
      method: "PUT",
      body: { status: "RETURNED" },
      messages: { conflict: "Peminjaman ini sudah dikembalikan. Muat ulang daftar." },
    }),
  remove: (id) => api(`/loans/${id}`, { method: "DELETE" }),
};
